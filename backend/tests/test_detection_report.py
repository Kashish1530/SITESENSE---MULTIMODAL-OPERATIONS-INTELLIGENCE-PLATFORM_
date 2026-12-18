import uuid
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.users_sites import Company, Site, User

settings = get_settings()
DEFAULT_PASSWORD = "SiteSense@2026"
BASE = f"{settings.API_V1_PREFIX}"


def _unique_email(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}@sitesense.test"


def _login(client: TestClient, email: str) -> dict:
    response = client.post(
        f"{BASE}/auth/login",
        json={"email": email, "password": DEFAULT_PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def _seed_report_data(
    *,
    site: Site | None = None,
    inspection: Inspection | None = None,
    media_type: str = "image",
    with_finding: bool = True,
    rule_parameters: dict | None = None,
    finding_status: str = "fail",
    finding_severity: str = "critical",
    detection_frame_no: int | None = None,
    detection_metadata: dict | None = None,
    detection_timestamp_seconds: float | None = None,
) -> dict:
    session: Session = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    password = hash_password(DEFAULT_PASSWORD)
    try:
        # Privileged users fail closed without a resolvable company: bind
        # manager + site to one shared company (same-company access).
        company = Company(name=f"Report Co {suffix}", code=f"DR{suffix[:6].upper()}")
        session.add(company)
        session.flush()

        manager = User(
            name=f"Report Manager {suffix}",
            email=f"report_manager_{suffix}@sitesense.test",
            role="manager",
            company_id=company.id,
            password_hash=password,
        )
        session.add(manager)
        session.flush()

        if site is None:
            site = Site(
                name=f"Report Site {suffix}",
                type="warehouse",
                company_id=company.id,
                active=True,
            )
            session.add(site)
            session.flush()

        if inspection is None:
            inspection = Inspection(
                site_id=site.id,
                user_id=manager.id,
                status="completed",
                summary="Detection report test inspection",
            )
            session.add(inspection)
            session.flush()

        media = Media(
            inspection_id=inspection.id,
            type=media_type,
            path=f"uploads/{suffix}/site_camera.jpg",
            filename="site_camera.jpg",
            mime_type="image/jpeg",
        )
        session.add(media)
        session.flush()

        detection = Detection(
            media_id=media.id,
            class_name="person",
            bbox=[100.0, 120.0, 240.0, 480.0],
            confidence=0.87,
            zone="General Site Area",
            frame_no=detection_frame_no,
            timestamp_seconds=detection_timestamp_seconds,
            metadata_json=detection_metadata,
            model_version="yolo11s_sitesense_best3",
        )
        session.add(detection)
        session.flush()

        rule = Rule(
            name=f"Hardhat Mandate {suffix}",
            description="Workers must wear a safety helmet.",
            rule_type="required_object",
            parameters=rule_parameters or {},
            policy_ref="PPE-001 · Head Protection",
            severity="critical",
            is_active=True,
        )
        session.add(rule)
        session.flush()

        if with_finding:
            session.add(
                Finding(
                    inspection_id=inspection.id,
                    media_id=media.id,
                    rule_id=rule.id,
                    status=finding_status,
                    severity=finding_severity,
                    reasoning=(
                        "Evidence is inconclusive; manual review is required."
                        if finding_status == "review"
                        else (
                            "2 of 3 detected worker(s) observed without mandatory "
                            "safety helmet."
                        )
                    ),
                    evidence_ids=[str(detection.id)],
                )
            )

        session.commit()
        return {
            "manager_email": manager.email,
            "site_id": site.id,
            "inspection_id": inspection.id,
            "media_id": media.id,
            "detection_id": detection.id,
            "rule_id": rule.id,
        }
    finally:
        session.close()


def test_complete_report_includes_observation_compliance_policy_and_recommendation(
    client: TestClient,
):
    data = _seed_report_data(
        rule_parameters={"recommendation": "Stop work and fit helmets."},
        detection_frame_no=315,
        detection_timestamp_seconds=12.5,
    )
    headers = _login(client, data["manager_email"])

    response = client.get(
        (
            f"{BASE}/inspections/{data['inspection_id']}/detections/"
            f"{data['detection_id']}/report"
        ),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["detection_id"] == str(data["detection_id"])
    assert body["report_status"] == "complete"
    assert "person" in body["observation"]
    assert "87.0%" in body["observation"]
    assert body["compliance"]["status"] == "fail"
    assert body["compliance"]["policy_reference"] == "PPE-001 · Head Protection"
    assert (
        body["compliance"]["interpretation"]
        == "2 of 3 detected worker(s) observed without mandatory safety helmet."
    )
    assert body["recommendation"] == "Stop work and fit helmets."
    assert body["recommendation_source"] == "rule_parameters"
    assert body["evidence"]["media_id"] == str(data["media_id"])
    assert body["evidence"]["bbox"] == [100.0, 120.0, 240.0, 480.0]
    assert body["frame_no"] == 315
    assert body["evidence"]["frame_no"] == 315
    assert body["evidence"]["timestamp_sec"] == 12.5


def test_report_falls_back_to_system_recommendation(client: TestClient):
    data = _seed_report_data(rule_parameters={})
    headers = _login(client, data["manager_email"])

    response = client.get(
        (
            f"{BASE}/inspections/{data['inspection_id']}/detections/"
            f"{data['detection_id']}/report"
        ),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["report_status"] == "complete"
    assert body["recommendation_source"] == "system_default"
    assert body["recommendation"]


def test_missing_finding_state(client: TestClient):
    data = _seed_report_data(with_finding=False)
    headers = _login(client, data["manager_email"])

    response = client.get(
        (
            f"{BASE}/inspections/{data['inspection_id']}/detections/"
            f"{data['detection_id']}/report"
        ),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["report_status"] == "missing_finding"
    assert body["compliance"] is None
    assert "No compliance finding" in body["message"]
    assert body["recommendation_source"] == "system_default"


def test_missing_evidence_state_for_non_visual_media(client: TestClient):
    data = _seed_report_data(media_type="doc")
    headers = _login(client, data["manager_email"])

    response = client.get(
        (
            f"{BASE}/inspections/{data['inspection_id']}/detections/"
            f"{data['detection_id']}/report"
        ),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["report_status"] == "missing_evidence"
    assert "no renderable image or video evidence" in body["message"].lower()


def test_detection_not_found_returns_404(client: TestClient):
    data = _seed_report_data()
    headers = _login(client, data["manager_email"])

    response = client.get(
        (
            f"{BASE}/inspections/{data['inspection_id']}/detections/"
            f"{uuid.uuid4()}/report"
        ),
        headers=headers,
    )

    assert response.status_code == 404


def test_detection_from_another_inspection_returns_404(client: TestClient):
    first = _seed_report_data()
    session: Session = SessionLocal()
    try:
        site = session.query(Site).filter(Site.id == first["site_id"]).first()
        manager = (
            session.query(User)
            .filter(User.email == first["manager_email"])
            .first()
        )
        second_inspection = Inspection(
            site_id=site.id,
            user_id=manager.id,
            status="completed",
            summary="Second inspection",
        )
        session.add(second_inspection)
        session.flush()
        second_media = Media(
            inspection_id=second_inspection.id,
            type="image",
            path="uploads/second/site_camera.jpg",
            filename="site_camera.jpg",
            mime_type="image/jpeg",
        )
        session.add(second_media)
        session.flush()
        second_detection = Detection(
            media_id=second_media.id,
            class_name="person",
            bbox=[1.0, 2.0, 3.0, 4.0],
            confidence=0.5,
        )
        session.add(second_detection)
        session.commit()
        second_detection_id = second_detection.id
    finally:
        session.close()

    headers = _login(client, first["manager_email"])

    response = client.get(
        (
            f"{BASE}/inspections/{first['inspection_id']}/detections/"
            f"{second_detection_id}/report"
        ),
        headers=headers,
    )

    assert response.status_code == 404


def test_requires_authentication(client: TestClient):
    data = _seed_report_data()

    response = client.get(
        (
            f"{BASE}/inspections/{data['inspection_id']}/detections/"
            f"{data['detection_id']}/report"
        )
    )

    assert response.status_code == 401


def test_field_user_without_site_membership_is_forbidden(client: TestClient):
    data = _seed_report_data()
    session: Session = SessionLocal()
    try:
        email = _unique_email("report_field")
        session.add(
            User(
                name="Report Field User",
                email=email,
                role="field",
                password_hash=hash_password(DEFAULT_PASSWORD),
            )
        )
        session.commit()
    finally:
        session.close()

    headers = _login(client, email)
    response = client.get(
        (
            f"{BASE}/inspections/{data['inspection_id']}/detections/"
            f"{data['detection_id']}/report"
        ),
        headers=headers,
    )

    assert response.status_code == 403


def test_field_user_with_site_assignment_can_read_report(client: TestClient):
    data = _seed_report_data()
    session: Session = SessionLocal()
    try:
        email = _unique_email("report_field_member")
        field_user = User(
            name="Report Field Member",
            email=email,
            role="field",
            site_id=data["site_id"],
            password_hash=hash_password(DEFAULT_PASSWORD),
        )
        session.add(field_user)
        session.commit()
    finally:
        session.close()

    headers = _login(client, email)
    response = client.get(
        (
            f"{BASE}/inspections/{data['inspection_id']}/detections/"
            f"{data['detection_id']}/report"
        ),
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["report_status"] == "complete"


def test_m3_12_detection_report_quality_evaluation_covers_all_evidence_classes(
    client: TestClient, tmp_path
):
    """Score actual API reports for compliant, failed, ambiguous, and insufficient evidence."""
    from app.schemas.detection_report import DetectionReportResponse

    cases = [
        ("compliant", {"finding_status": "pass"}, "pass", "complete"),
        ("non_compliant", {"finding_status": "fail"}, "fail", "complete"),
        ("ambiguous", {"finding_status": "review"}, "review", "complete"),
        (
            "insufficient_evidence",
            {"finding_status": "fail", "media_type": "doc"},
            "fail",
            "missing_evidence",
        ),
    ]
    category_results = {}

    for category, seed_kwargs, expected_compliance, expected_report_status in cases:
        data = _seed_report_data(**seed_kwargs)
        response = client.get(
            (
                f"{BASE}/inspections/{data['inspection_id']}/detections/"
                f"{data['detection_id']}/report"
            ),
            headers=_login(client, data["manager_email"]),
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        parsed = DetectionReportResponse.model_validate(payload)

        observation_supported = (
            "Detected person" in parsed.observation
            and "87.0%" in parsed.observation
        )
        evidence_linked = (
            str(parsed.detection_id) == str(data["detection_id"])
            and parsed.evidence is not None
            and str(parsed.evidence.media_id) == str(data["media_id"])
        )
        citation_correct = parsed.policy_reference == "PPE-001 · Head Protection"
        compliance_correct = (
            parsed.compliance.status == expected_compliance
            if parsed.compliance is not None
            else expected_report_status == "missing_finding"
        )
        uncertain_state_explicit = (
            parsed.report_status == expected_report_status
            and (
                expected_report_status == "complete"
                or bool(parsed.message)
            )
        )

        category_results[category] = {
            "schema_valid": True,
            "observation_supported": observation_supported,
            "evidence_linked": evidence_linked,
            "policy_citation_correct": citation_correct,
            "compliance_state_correct": compliance_correct,
            "uncertain_state_explicit": uncertain_state_explicit,
        }
        assert all(category_results[category].values()), category_results[category]

    evaluation = {
        "categories": category_results,
        "category_count": len(category_results),
        "passed_categories": sum(
            all(result.values()) for result in category_results.values()
        ),
    }
    output_path = tmp_path / "detection_report_quality_evaluation.json"
    output_path.write_text(json.dumps(evaluation, indent=2), encoding="utf-8")
    saved = json.loads(output_path.read_text(encoding="utf-8"))
    assert saved["category_count"] == 4
    assert saved["passed_categories"] == 4


def test_m3_12_standalone_labelled_evaluation_report(tmp_path):
    """Verify standalone 3.12 evaluator scores all 4 categories across 12 labelled cases."""
    from genai.evaluation.evaluate_detection_reports import run_detection_report_quality_evaluation

    eval_out = tmp_path / "detection_report_quality_evaluation.json"
    report = run_detection_report_quality_evaluation(output_path=eval_out, save_report=True)
    assert report["total_cases"] == 12
    assert report["passed_cases"] == 12
    assert report["overall_pass_rate_pct"] == 100.0
    assert set(report["categories"].keys()) == {
        "compliant",
        "non_compliant",
        "ambiguous",
        "insufficient_evidence",
    }
    for metrics in report["metrics"].values():
        assert metrics == 100.0
    assert eval_out.exists()
