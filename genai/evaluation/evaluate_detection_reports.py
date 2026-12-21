"""Standalone quality evaluator for per-detection compliance reports (Feature 3.12).

Evaluates detection-level reports across labelled examples covering:
  - compliant
  - non_compliant
  - ambiguous
  - insufficient_evidence

Measures factual accuracy, policy citation correctness, evidence linkage,
schema validity, and explicit uncertain/insufficient-evidence handling.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
for path in (str(PROJECT_ROOT), str(BACKEND_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import app.models  # noqa: F401
from agentic.security import ToolContext, reset_tool_context, set_tool_context
from agentic.tools.generate_report import generate_detection_report_impl
from app.db.base import Base
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Company, Site, User
from app.schemas.detection_report import DetectionReportResponse
from app.services.detection_report_service import DetectionReportService

DEFAULT_DATASET_PATH = Path(__file__).resolve().parent / "detection_report_eval_dataset.json"
DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent / "detection_report_quality_evaluation.json"


def run_detection_report_quality_evaluation(
    dataset_path: Optional[Path] = None,
    *,
    output_path: Optional[Path] = None,
    save_report: bool = True,
) -> Dict[str, Any]:
    """Run deterministic evaluation of M3.11/M3.12 detection-level reports against labelled cases."""
    src_path = Path(dataset_path or DEFAULT_DATASET_PATH)
    cases: List[Dict[str, Any]] = json.loads(src_path.read_text(encoding="utf-8"))

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    case_results: List[Dict[str, Any]] = []
    category_buckets: Dict[str, List[Dict[str, Any]]] = {}

    db = SessionFactory()
    try:
        company = Company(name="Eval Detection Co", code="EVALDR")
        db.add(company)
        db.flush()

        site = Site(name="Eval Site 1", type="warehouse", location="Bay 1", company_id=company.id, active=True)
        manager = User(
            name="Eval Manager",
            email="eval_mgr@sitesense.io",
            role="manager",
            company_id=company.id,
            password_hash="x",
        )
        db.add_all([site, manager])
        db.flush()

        inspection = Inspection(site_id=site.id, user_id=manager.id, status="completed", summary="M3.12 Eval")
        db.add(inspection)
        db.flush()

        ctx_token = set_tool_context(
            ToolContext.create(str(manager.id), "manager", site_ids=[site.id], company_id=company.id)
        )
        try:
            for idx, case in enumerate(cases, start=1):
                media_type = case["media_type"]
                ext = "pdf" if media_type == "doc" else ("mp4" if media_type == "video" else "jpg")
                media = Media(
                    inspection_id=inspection.id,
                    site_id=site.id,
                    type=media_type,
                    filename=f"eval_{idx}.{ext}",
                    path=f"uploads/eval/{idx}.{ext}",
                    mime_type="application/pdf" if media_type == "doc" else ("video/mp4" if media_type == "video" else "image/jpeg"),
                    uploaded_by=manager.id,
                )
                db.add(media)
                db.flush()

                det = Detection(
                    media_id=media.id,
                    site_id=site.id,
                    user_id=manager.id,
                    class_name=case["class_name"],
                    confidence=float(case["confidence"]),
                    bounding_box=[10.0, 20.0, 110.0, 220.0],
                    zone=case["zone"],
                    frame_no=0 if media_type == "image" else 5,
                    track_id=idx,
                    timestamp_seconds=0.0 if media_type == "image" else 1.5,
                )
                db.add(det)
                db.flush()

                for f_idx, f_status in enumerate(case.get("finding_statuses") or []):
                    rule_name = case.get("rule_name") or f"Rule {idx}.{f_idx}"
                    rule = Rule(
                        name=f"{rule_name} #{idx}.{f_idx}",
                        description="Evaluation rule",
                        rule_type="ppe_presence",
                        parameters={},
                        policy_ref=case.get("policy_ref"),
                        severity="high" if f_status == "fail" else "medium",
                    )
                    db.add(rule)
                    db.flush()
                    db.add(
                        Finding(
                            inspection_id=inspection.id,
                            site_id=site.id,
                            media_id=media.id,
                            rule_id=rule.id,
                            status=f_status,
                            severity=rule.severity,
                            evidence_ids=[str(det.id)],
                            reasoning=f"Evaluated {case['class_name']} in {case['zone']} ({f_status}).",
                        )
                    )
                db.commit()

                # 1. Evaluate DetectionReportService response schema & fields
                api_report = DetectionReportService.get_detection_report(
                    db, inspection.id, det.id, manager
                )
                schema_valid = True
                try:
                    parsed = DetectionReportResponse.model_validate(api_report.model_dump())
                except Exception:
                    schema_valid = False
                    parsed = api_report

                obs_text = (parsed.observation or "").lower()
                class_phrase = case["class_name"].replace("_", " ").lower()
                pct_phrase = f"{float(case['confidence']) * 100.0:.1f}%"
                observation_supported = class_phrase in obs_text and pct_phrase in obs_text

                evidence_linked = (
                    parsed.evidence is not None
                    and str(parsed.detection_id) == str(det.id)
                    and str(parsed.evidence.media_id) == str(media.id)
                )

                expected_ref = case.get("policy_ref") or None
                expected_status = case["expected_report_status"]
                actual_ref = parsed.policy_reference or None
                if expected_status == "uncertain":
                    # On conflicting/uncertain evidence, the API intentionally withholds a conclusive policy_reference.
                    policy_citation_correct = actual_ref is None
                else:
                    policy_citation_correct = (actual_ref == expected_ref) if expected_ref else (actual_ref is None)

                expected_comp = case.get("expected_compliance_status")
                compliance_correct = (
                    (parsed.compliance is not None and parsed.compliance.status == expected_comp)
                    if expected_comp is not None
                    else (parsed.compliance is None)
                )

                explicit_state_ok = parsed.report_status == expected_status and (
                    expected_status == "complete" or bool(parsed.message)
                )

                # 2. Evaluate agentic generate_detection_report_impl handling (uncertain/insufficient vs valid)
                agent_out = generate_detection_report_impl(
                    str(det.id),
                    policy_reference=expected_ref,
                    export_pdf=False,
                    db=db,
                )
                if case.get("expected_agent_uncertain"):
                    agent_ok = (agent_out.get("success") is False and agent_out.get("uncertain") is True)
                elif case.get("expected_agent_ineligible"):
                    agent_ok = (agent_out.get("success") is False and agent_out.get("eligible") is False)
                else:
                    agent_ok = (
                        agent_out.get("success") is True
                        and agent_out.get("policy_reference") == expected_ref
                    )

                factual_accuracy = observation_supported and compliance_correct and explicit_state_ok and agent_ok
                passed = all([
                    schema_valid,
                    factual_accuracy,
                    policy_citation_correct,
                    evidence_linked,
                ])
                row_summary = {
                    "case_id": case["case_id"],
                    "category": case["category"],
                    "schema_valid": schema_valid,
                    "factual_accuracy": factual_accuracy,
                    "policy_citation_correct": policy_citation_correct,
                    "evidence_linked": evidence_linked,
                    "explicit_uncertain_or_insufficient": explicit_state_ok and agent_ok,
                    "report_status": parsed.report_status,
                    "passed": passed,
                }
                case_results.append(row_summary)
                category_buckets.setdefault(case["category"], []).append(row_summary)
        finally:
            reset_tool_context(ctx_token)
    finally:
        db.close()

    categories_summary: Dict[str, Any] = {}
    for cat, rows in category_buckets.items():
        n = len(rows)
        categories_summary[cat] = {
            "total": n,
            "passed": sum(1 for r in rows if r["passed"]),
            "schema_validity_pct": round(sum(1 for r in rows if r["schema_valid"]) * 100.0 / n, 2),
            "factual_accuracy_pct": round(sum(1 for r in rows if r["factual_accuracy"]) * 100.0 / n, 2),
            "policy_citation_correctness_pct": round(sum(1 for r in rows if r["policy_citation_correct"]) * 100.0 / n, 2),
            "evidence_linkage_pct": round(sum(1 for r in rows if r["evidence_linked"]) * 100.0 / n, 2),
        }

    total_cases = len(case_results)
    report = {
        "total_cases": total_cases,
        "passed_cases": sum(1 for r in case_results if r["passed"]),
        "overall_pass_rate_pct": round(sum(1 for r in case_results if r["passed"]) * 100.0 / max(1, total_cases), 2),
        "metrics": {
            "schema_validity_pct": round(sum(1 for r in case_results if r["schema_valid"]) * 100.0 / max(1, total_cases), 2),
            "factual_accuracy_pct": round(sum(1 for r in case_results if r["factual_accuracy"]) * 100.0 / max(1, total_cases), 2),
            "policy_citation_correctness_pct": round(sum(1 for r in case_results if r["policy_citation_correct"]) * 100.0 / max(1, total_cases), 2),
            "evidence_linkage_pct": round(sum(1 for r in case_results if r["evidence_linked"]) * 100.0 / max(1, total_cases), 2),
        },
        "categories": categories_summary,
        "cases": case_results,
    }

    if save_report:
        dest = Path(output_path or DEFAULT_OUTPUT_PATH)
        dest.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


if __name__ == "__main__":
    out = run_detection_report_quality_evaluation(save_report=True)
    print(json.dumps(out, indent=2))
