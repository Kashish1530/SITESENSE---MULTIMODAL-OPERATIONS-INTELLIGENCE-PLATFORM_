"""Tests for Feature 7.5 (Cost & Latency Tracking) and Feature 7.6 (Drift Monitoring)."""

from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient

from app.config.settings import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.agent_review import ChatMessage, ChatSession
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.system import RequestTraceRecord
from app.models.users_sites import Company, Site, User

BASE = get_settings().API_V1_PREFIX
PASSWORD = "SiteSense@2026"


def _login(client: TestClient, email: str) -> dict:
    resp = client.post(f"{BASE}/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_m7_5_cost_latency_per_endpoint_daily_spend_and_10x_projection(client: TestClient):
    """7.5: Verifies per-endpoint p50/p95 latencies, cost per question & inspection, daily spend, and 10x monthly projection."""
    suffix = uuid.uuid4().hex[:8]
    now = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        company_a = Company(name=f"Obs Co A {suffix}", code=f"OCA{suffix[:4].upper()}")
        company_b = Company(name=f"Obs Co B {suffix}", code=f"OCB{suffix[:4].upper()}")
        db.add_all([company_a, company_b])
        db.flush()

        site_a = Site(name=f"Obs Site A {suffix}", type="warehouse", company_id=company_a.id, active=True)
        site_b = Site(name=f"Obs Site B {suffix}", type="warehouse", company_id=company_b.id, active=True)
        db.add_all([site_a, site_b])
        db.flush()

        mgr_a = User(
            name="Obs Manager A",
            email=f"obs_mgr_a_{suffix}@sitesense.test",
            role="manager",
            company_id=company_a.id,
            site_id=site_a.id,
            password_hash=hash_password(PASSWORD),
        )
        field_a = User(
            name="Obs Field A",
            email=f"obs_fld_a_{suffix}@sitesense.test",
            role="field",
            company_id=company_a.id,
            site_id=site_a.id,
            password_hash=hash_password(PASSWORD),
        )
        mgr_b = User(
            name="Obs Manager B",
            email=f"obs_mgr_b_{suffix}@sitesense.test",
            role="manager",
            company_id=company_b.id,
            site_id=site_b.id,
            password_hash=hash_password(PASSWORD),
        )
        db.add_all([mgr_a, field_a, mgr_b])
        db.flush()

        # Seed per-endpoint RequestTraceRecords
        for idx, dur in enumerate([10.0, 20.0, 30.0, 40.0, 100.0]):
            db.add(
                RequestTraceRecord(
                    trace_id=f"tr-chat-{suffix}-{idx}",
                    user_id=mgr_a.id,
                    root_name="POST /api/v1/chat/sessions/messages",
                    method="POST",
                    path="/api/v1/chat/sessions/{id}/messages",
                    status_code=200,
                    status="ok",
                    total_duration_ms=dur,
                    span_count=2,
                    spans=[],
                    created_at=now - timedelta(days=1),
                )
            )
        for idx, dur in enumerate([5.0, 10.0, 15.0]):
            db.add(
                RequestTraceRecord(
                    trace_id=f"tr-insp-{suffix}-{idx}",
                    user_id=mgr_a.id,
                    root_name="GET /api/v1/inspections",
                    method="GET",
                    path="/api/v1/inspections",
                    status_code=200,
                    status="ok",
                    total_duration_ms=dur,
                    span_count=1,
                    spans=[],
                    created_at=now,
                )
            )

        # Seed 2 inspections and 4 agent questions across 2 days with known token & cost values
        insp1 = Inspection(site_id=site_a.id, user_id=mgr_a.id, status="completed", created_at=now - timedelta(days=1))
        insp2 = Inspection(site_id=site_a.id, user_id=mgr_a.id, status="completed", created_at=now)
        db.add_all([insp1, insp2])
        db.flush()

        sess = ChatSession(user_id=mgr_a.id, site_id=site_a.id, title="Obs Cost Session")
        db.add(sess)
        db.flush()
        for day_offset, cost_val, tok_val in [(1, 0.02, 400), (1, 0.04, 600), (0, 0.06, 800), (0, 0.08, 1200)]:
            dt = now - timedelta(days=day_offset)
            db.add(
                ChatMessage(
                    user_id=mgr_a.id,
                    session_id=sess.id,
                    user_message="Check compliance",
                    assistant_response="Compliant.",
                    route="policy",
                    total_tokens=tok_val,
                    prompt_tokens=tok_val // 2,
                    completion_tokens=tok_val // 2,
                    token_source="provider",
                    cost_usd=cost_val,
                    cost_source="provider",
                    total_latency_ms=250.0,
                    started_at=dt,
                    created_at=dt,
                )
            )
        db.commit()
        site_a_id = str(site_a.id)
        mgr_a_email = mgr_a.email
        field_a_email = field_a.email
        mgr_b_email = mgr_b.email
    finally:
        db.close()

    mgr_hdrs = _login(client, mgr_a_email)
    field_hdrs = _login(client, field_a_email)
    other_hdrs = _login(client, mgr_b_email)

    # RBAC and cross-company isolation
    assert client.get(f"{BASE}/traces/observability/cost-latency", headers=field_hdrs).status_code == 403
    assert (
        client.get(
            f"{BASE}/traces/observability/cost-latency",
            params={"site_id": site_a_id},
            headers=other_hdrs,
        ).status_code
        == 403
    )

    resp = client.get(
        f"{BASE}/traces/observability/cost-latency",
        params={
            "site_id": site_a_id,
            "window_days": 30,
            "stated_daily_questions": 100,
            "stated_daily_inspections": 10,
        },
        headers=mgr_hdrs,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["total_tokens"] == 3000
    assert abs(body["total_cost_usd"] - 0.20) < 1e-5
    assert body["agent_questions_count"] == 4
    assert body["inspections_count"] == 2
    # $0.20 / 4 questions = $0.05 per agent question
    assert abs(body["cost_per_agent_question_usd"] - 0.05) < 1e-5
    assert body["cost_per_inspection_usd"] > 0.0

    # Endpoint p50/p95 latencies computed per endpoint
    endpoints = {f"{ep['method']} {ep['path']}": ep for ep in body["endpoint_latencies"]}
    chat_ep = endpoints["POST /api/v1/chat/sessions/{id}/messages"]
    assert chat_ep["request_count"] == 5
    assert chat_ep["p50_latency_ms"] == 30.0
    assert chat_ep["p95_latency_ms"] == 88.0

    insp_ep = endpoints["GET /api/v1/inspections"]
    assert insp_ep["request_count"] == 3
    assert insp_ep["p50_latency_ms"] == 10.0

    # Daily spend breakdown across 2 days
    assert len(body["daily_spend"]) == 2
    assert abs(sum(d["total_cost_usd"] for d in body["daily_spend"]) - 0.20) < 1e-5

    # Monthly & 10x projections at stated volume
    proj = body["projection"]
    assert proj["stated_daily_agent_questions"] == 100.0
    assert proj["stated_daily_inspections"] == 10.0
    assert proj["projected_monthly_cost_usd"] > 0.0
    assert abs(proj["projected_monthly_cost_10x_usd"] - proj["projected_monthly_cost_usd"] * 10.0) < 1e-2


def test_m7_6_drift_monitor_flags_artificially_anomalous_batch(client: TestClient):
    """7.6: Normal multi-day distribution passes healthy; artificially anomalous day triggers detection/confidence/refusal flags."""
    suffix = uuid.uuid4().hex[:8]
    now = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        company = Company(name=f"Drift Corp {suffix}", code=f"DRC{suffix[:4].upper()}")
        db.add(company)
        db.flush()
        site = Site(name=f"Drift Site {suffix}", type="warehouse", company_id=company.id, active=True)
        db.add(site)
        db.flush()
        manager = User(
            name="Drift Manager",
            email=f"drift_mgr_{suffix}@sitesense.test",
            role="manager",
            company_id=company.id,
            site_id=site.id,
            password_hash=hash_password(PASSWORD),
        )
        db.add(manager)
        db.flush()

        insp = Inspection(site_id=site.id, user_id=manager.id, status="completed")
        db.add(insp)
        db.flush()
        media = Media(
            inspection_id=insp.id,
            site_id=site.id,
            type="image",
            path="drift/sample.jpg",
            filename="sample.jpg",
            mime_type="image/jpeg",
        )
        db.add(media)
        db.flush()
        sess = ChatSession(user_id=manager.id, site_id=site.id, title="Drift Chat")
        db.add(sess)
        db.flush()

        # 5 normal baseline days: ~3 high-conf detections/day & 0% refusals
        for day_offset in range(6, 1, -1):
            dt = now - timedelta(days=day_offset)
            for _ in range(3):
                db.add(
                    Detection(
                        media_id=media.id,
                        site_id=site.id,
                        class_name="person",
                        bbox=[10.0, 10.0, 50.0, 50.0],
                        confidence=0.92,
                        created_at=dt,
                    )
                )
            for _ in range(3):
                db.add(
                    ChatMessage(
                        user_id=manager.id,
                        session_id=sess.id,
                        user_message="PPE rule?",
                        assistant_response="Hardhats are required per PPE-001.",
                        route="policy",
                        started_at=dt,
                        created_at=dt,
                    )
                )

        # Inject artificially anomalous batch on day_offset = 1:
        # 25 detections (spike), low confidence ~0.35 (drop & low-conf spike), and 4/4 refusals (refusal spike)
        anom_dt = now - timedelta(days=1)
        anom_day_str = anom_dt.strftime("%Y-%m-%d")
        for _ in range(25):
            db.add(
                Detection(
                    media_id=media.id,
                    site_id=site.id,
                    class_name="person",
                    bbox=[10.0, 10.0, 50.0, 50.0],
                    confidence=0.35,
                    created_at=anom_dt,
                )
            )
        for _ in range(4):
            db.add(
                ChatMessage(
                    user_id=manager.id,
                    session_id=sess.id,
                    user_message="Unknown check?",
                    assistant_response="I cannot answer because insufficient evidence was retrieved.",
                    route="blocked",
                    started_at=anom_dt,
                    created_at=anom_dt,
                )
            )
        db.commit()
        site_id = str(site.id)
        mgr_email = manager.email
    finally:
        db.close()

    hdrs = _login(client, mgr_email)
    resp = client.get(
        f"{BASE}/traces/observability/drift",
        params={"site_id": site_id, "window_days": 30},
        headers=hdrs,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["status"] == "anomalous"
    assert body["anomalous_days_count"] == 1
    flagged = body["anomalous_days"][0]
    assert flagged["date"] == anom_day_str
    assert flagged["detection_count"] == 25
    assert flagged["refusal_rate"] == 1.0
    reasons_text = " ".join(flagged["anomaly_reasons"])
    assert "detection_count_spike" in reasons_text
    assert "confidence_drop" in reasons_text
    assert "low_confidence_spike" in reasons_text
    assert "refusal_rate_spike" in reasons_text
