"""On-demand per-detection report assembly.

The report is derived from persisted Detection, Media, Finding, and Rule rows.
Nothing is written and no per-detection report table exists. A detection is
linked to its compliance interpretation through ``Finding.evidence_ids``, which
stores detection id strings.
"""

from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
import uuid

from sqlalchemy.orm import Session

from app.api.deps import verify_site_access
from app.core.exceptions import NotFoundError
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.system import Report
from app.models.users_sites import User
from app.schemas.detection_report import (
    DetectionAgentReportItem,
    DetectionAgentReportRunRequest,
    DetectionReportCompliance,
    DetectionReportEvidence,
    DetectionReportResponse,
    InspectionDetectionAgentReportBatchResponse,
)

_FAIL_STATUS_ORDER = {"fail": 0, "review": 1, "pass": 2}


class DetectionReportService:
    """Builds a read-only report for a single detection."""

    @classmethod
    def get_detection_report(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        detection_id: uuid.UUID,
        current_user: User,
    ) -> DetectionReportResponse:
        inspection = (
            db.query(Inspection)
            .filter(Inspection.id == inspection_id)
            .first()
        )
        if not inspection:
            raise NotFoundError(
                message=f"Inspection '{inspection_id}' not found."
            )

        verify_site_access(inspection.site_id, current_user, db)

        row = (
            db.query(Detection, Media)
            .join(Media, Media.id == Detection.media_id)
            .filter(
                Detection.id == detection_id,
                Media.inspection_id == inspection_id,
            )
            .first()
        )
        if not row:
            # A detection in another inspection must not leak through this
            # endpoint, so both "unknown" and "wrong inspection" are 404.
            raise NotFoundError(
                message=(
                    f"Detection '{detection_id}' not found in inspection "
                    f"'{inspection_id}'."
                )
            )

        detection, media = row

        finding, rule = cls._resolve_finding(db, inspection_id, detection)

        compliance = cls._build_compliance(finding, rule)
        recommendation, recommendation_source = cls._build_recommendation(
            finding, rule
        )

        evidence = cls._build_evidence(media, detection)
        report_status, message = cls._resolve_status(finding, evidence)

        stored_report = (
            db.query(Report)
            .filter(Report.detection_id == detection.id)
            .order_by(Report.created_at.desc())
            .first()
        )
        trace_meta: Dict[str, Any] = (
            dict(stored_report.agent_run_trace)
            if stored_report is not None and isinstance(stored_report.agent_run_trace, dict)
            else {}
        )
        stored_policy_ref = (
            stored_report.policy_reference
            if stored_report is not None and stored_report.policy_reference
            else (compliance.policy_reference if compliance else None)
        )

        return DetectionReportResponse(
            detection_id=detection.id,
            inspection_id=inspection_id,
            site_id=inspection.site_id,
            media_id=detection.media_id,
            report_id=stored_report.id if stored_report is not None else None,
            class_name=detection.class_name,
            confidence=detection.confidence,
            zone=detection.zone,
            frame_no=detection.frame_no,
            track_id=detection.track_id,
            timestamp_seconds=detection.timestamp_seconds,
            bbox=list(detection.bbox or []),
            model_version=detection.model_version,
            created_at=detection.created_at,
            observation=cls._build_observation(detection),
            compliance=compliance,
            recommendation=recommendation,
            recommendation_source=recommendation_source,
            report_status=report_status,
            message=message,
            evidence=evidence,
            policy_reference=stored_policy_ref,
            agent_run_id=trace_meta.get("agent_run_id"),
            trace_id=trace_meta.get("trace_id"),
            tools_used=list(trace_meta.get("tools_used") or []),
            sources_used=list(trace_meta.get("sources_used") or []),
            download_url=trace_meta.get("download_url"),
            stored_summary=stored_report.summary if stored_report is not None else None,
            agent_run_trace=trace_meta or None,
            generated_at=stored_report.created_at if stored_report is not None else datetime.now(timezone.utc),
        )

    @classmethod
    def _ensure_agent_workflow_loaded(cls) -> None:
        repo_root = str(Path(__file__).resolve().parents[3])
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)

    @classmethod
    def generate_agent_report_for_detection(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        detection_id: uuid.UUID,
        current_user: User,
        payload: Optional[DetectionAgentReportRunRequest] = None,
    ) -> DetectionAgentReportItem:
        """Run the Feature 4.12 agent workflow for one detection and return the stored report."""
        inspection = (
            db.query(Inspection)
            .filter(Inspection.id == inspection_id)
            .first()
        )
        if not inspection:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")

        verify_site_access(inspection.site_id, current_user, db)

        row = (
            db.query(Detection, Media)
            .join(Media, Media.id == Detection.media_id)
            .filter(
                Detection.id == detection_id,
                Media.inspection_id == inspection_id,
            )
            .first()
        )
        if not row:
            raise NotFoundError(
                message=(
                    f"Detection '{detection_id}' not found in inspection "
                    f"'{inspection_id}'."
                )
            )

        cls._ensure_agent_workflow_loaded()
        from agentic.detection_report_workflow import run_detection_report_for_detection
        from agentic.security import ToolContext

        req = payload or DetectionAgentReportRunRequest()
        ctx = ToolContext.from_user(current_user, session_site_id=inspection.site_id)
        res = run_detection_report_for_detection(
            detection_id,
            tool_context=ctx,
            export_pdf=req.export_pdf,
            min_confidence=req.min_confidence,
            only_violations=req.only_violations,
            force=req.force,
            db=db,
        )
        full_report = (
            cls.get_detection_report(db, inspection_id, detection_id, current_user)
            if res.get("success")
            else None
        )
        return DetectionAgentReportItem(
            detection_id=detection_id,
            inspection_id=inspection_id,
            site_id=inspection.site_id,
            eligible=bool(res.get("eligible", False)),
            reason=res.get("reason") or res.get("error"),
            status=str(res.get("status") or ("generated" if res.get("success") else "failed")),
            report_id=uuid.UUID(str(res["report_id"])) if res.get("report_id") else None,
            policy_reference=res.get("policy_reference"),
            evidence=res.get("evidence"),
            download_url=res.get("download_url"),
            summary=res.get("summary"),
            agent_run_id=res.get("agent_run_id"),
            trace_id=res.get("trace_id"),
            tools_used=list(res.get("tools_used") or []),
            sources_used=list(res.get("sources_used") or []),
            report=full_report,
        )

    @classmethod
    def generate_agent_reports_for_inspection(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        current_user: User,
        payload: Optional[DetectionAgentReportRunRequest] = None,
    ) -> InspectionDetectionAgentReportBatchResponse:
        """Run one Feature 4.12 agent workflow per eligible detection in an inspection."""
        inspection = (
            db.query(Inspection)
            .filter(Inspection.id == inspection_id)
            .first()
        )
        if not inspection:
            raise NotFoundError(message=f"Inspection '{inspection_id}' not found.")

        verify_site_access(inspection.site_id, current_user, db)

        cls._ensure_agent_workflow_loaded()
        from agentic.detection_report_workflow import run_inspection_detection_reports_workflow
        from agentic.security import ToolContext

        req = payload or DetectionAgentReportRunRequest()
        ctx = ToolContext.from_user(current_user, session_site_id=inspection.site_id)
        batch = run_inspection_detection_reports_workflow(
            inspection_id,
            tool_context=ctx,
            export_pdf=req.export_pdf,
            min_confidence=req.min_confidence,
            only_violations=req.only_violations,
            force=req.force,
            db=db,
        )
        items = [
            DetectionAgentReportItem(
                detection_id=uuid.UUID(str(item["detection_id"])),
                inspection_id=inspection_id,
                site_id=inspection.site_id,
                eligible=bool(item.get("eligible", False)),
                reason=item.get("reason") or item.get("error"),
                status=str(item.get("status") or "failed"),
                report_id=uuid.UUID(str(item["report_id"])) if item.get("report_id") else None,
                policy_reference=item.get("policy_reference"),
                evidence=item.get("evidence"),
                download_url=item.get("download_url"),
                summary=item.get("summary"),
                agent_run_id=item.get("agent_run_id"),
                trace_id=item.get("trace_id"),
                tools_used=list(item.get("tools_used") or []),
                sources_used=list(item.get("sources_used") or []),
            )
            for item in (batch.get("items") or [])
        ]
        return InspectionDetectionAgentReportBatchResponse(
            inspection_id=inspection_id,
            site_id=inspection.site_id,
            total_detections=int(batch.get("total_detections", 0)),
            eligible_count=int(batch.get("eligible_count", 0)),
            generated_count=int(batch.get("generated_count", 0)),
            skipped_count=int(batch.get("skipped_count", 0)),
            failed_count=int(batch.get("failed_count", 0)),
            items=items,
        )

    @classmethod
    def _resolve_finding(
        cls,
        db: Session,
        inspection_id: uuid.UUID,
        detection: Detection,
    ) -> tuple[Optional[Finding], Optional[Rule]]:
        """Return the strongest finding that references this detection id.

        Findings are scoped to the inspection. ``evidence_ids`` is a JSON list
        of free-form strings, so membership is checked in Python rather than
        with a JSON operator that would behave differently across Postgres and
        SQLite test databases.
        """
        detection_key = str(detection.id)
        candidates: List[Finding] = []
        for finding in (
            db.query(Finding)
            .filter(Finding.inspection_id == inspection_id)
            .all()
        ):
            evidence_ids = finding.evidence_ids or []
            normalized = {
                str(value).strip() for value in evidence_ids if value
            }
            if detection_key in normalized:
                candidates.append(finding)

        if not candidates:
            return None, None

        # A failing interpretation wins over review and pass. Newest wins ties.
        candidates.sort(
            key=lambda item: (
                _FAIL_STATUS_ORDER.get((item.status or "").lower(), 3),
                -(item.created_at.timestamp() if item.created_at else 0),
            )
        )
        finding = candidates[0]
        rule = (
            db.query(Rule).filter(Rule.id == finding.rule_id).first()
            if finding.rule_id
            else None
        )
        return finding, rule

    @classmethod
    def _build_observation(cls, detection: Detection) -> str:
        label = (detection.class_name or "object").replace("_", " ")
        parts = [
            f"Detected {label} at {detection.confidence * 100:.1f}% confidence."
        ]
        if detection.zone:
            parts.append(f"Spatial zone: {detection.zone}.")
        if detection.frame_no is not None:
            parts.append(f"Video frame: {detection.frame_no}.")
        return " ".join(parts)

    @classmethod
    def _build_compliance(
        cls,
        finding: Optional[Finding],
        rule: Optional[Rule],
    ) -> Optional[DetectionReportCompliance]:
        if not finding:
            return None

        return DetectionReportCompliance(
            finding_id=finding.id,
            status=finding.status,
            severity=finding.severity,
            rule_id=finding.rule_id,
            rule_name=rule.name if rule else None,
            interpretation=(
                finding.reasoning
                or (rule.description if rule else None)
            ),
            policy_reference=rule.policy_ref if rule else None,
        )

    @classmethod
    def _build_recommendation(
        cls,
        finding: Optional[Finding],
        rule: Optional[Rule],
    ) -> tuple[str, str]:
        # Rule parameters are JSON and may predate the recommendation key.
        parameters = getattr(rule, "parameters", None) if rule else None
        if isinstance(parameters, dict):
            configured = parameters.get("recommendation")
            if isinstance(configured, str) and configured.strip():
                return configured.strip(), "rule_parameters"

        return cls._default_recommendation(finding), "system_default"

    @classmethod
    def _default_recommendation(
        cls, finding: Optional[Finding]
    ) -> str:
        if not finding:
            return (
                "No compliance finding is linked to this detection. Re-run "
                "detection or review the inspection findings before acting on "
                "this evidence."
            )

        status = (finding.status or "").lower()
        if status == "pass":
            return (
                "No corrective action required. Maintain the current controls "
                "and re-inspect on the next scheduled round."
            )

        severity = (finding.severity or "").lower()
        if severity == "critical":
            return (
                "Stop work in the affected area, remove the hazard, and "
                "re-inspect before work resumes."
            )
        if severity == "high":
            return (
                "Address the identified hazard before continuing work in the "
                "affected area, then re-inspect."
            )
        return (
            "Review the affected area, correct the issue, and re-inspect to "
            "confirm compliance."
        )

    @classmethod
    def _build_evidence(
        cls,
        media: Media,
        detection: Detection,
    ) -> DetectionReportEvidence:
        metadata = detection.metadata_json if isinstance(detection.metadata_json, dict) else {}
        raw_timestamp = metadata.get("timestamp_sec")
        if raw_timestamp is None:
            raw_timestamp = metadata.get("timestamp_seconds")
        if raw_timestamp is None and detection.timestamp_seconds is not None and (
            float(detection.timestamp_seconds) > 0.0 or media.type == "video"
        ):
            raw_timestamp = detection.timestamp_seconds
        try:
            timestamp_sec = float(raw_timestamp) if raw_timestamp is not None else None
        except (TypeError, ValueError):
            timestamp_sec = None
        return DetectionReportEvidence(
            media_id=media.id,
            media_type=media.type,
            filename=media.filename,
            mime_type=media.mime_type,
            is_annotated=bool(media.annotated_path),
            annotated_available=bool(media.annotated_path),
            original_available=bool(media.path),
            frame_no=detection.frame_no,
            timestamp_sec=timestamp_sec,
            bbox=list(detection.bbox or []),
        )

    @classmethod
    def _resolve_status(
        cls,
        finding: Optional[Finding],
        evidence: DetectionReportEvidence,
    ) -> tuple[str, Optional[str]]:
        if not finding:
            return (
                "missing_finding",
                "No compliance finding references this detection. The "
                "detection exists, but its report cannot be completed until a "
                "linked finding is available.",
            )

        usable_type = evidence.media_type in ("image", "video")
        has_source = evidence.original_available or evidence.annotated_available
        if not usable_type or not has_source:
            return (
                "missing_evidence",
                "The linked finding is available, but no renderable image or "
                "video evidence is attached to this detection.",
            )

        return "complete", None
