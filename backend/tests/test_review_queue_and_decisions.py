"""M6.13 tests: review queue scoping, pagination and decision persistence."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.models.agent_review import Review
from app.models.computer_vision import Detection
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Extraction, Finding, Rule
from app.models.users_sites import Company, Site, User
from app.services.review_service import ReviewService

QUEUE_URL = "/api/v1/reviews/queue"
REVIEWS_URL = "/api/v1/reviews"
HISTORY_URL = "/api/v1/reviews/history"

# Site A is private to this module, so its pending queue size is exact:
# 5 findings + 3 extractions + 2 low-confidence detections.
SITE_A_PENDING_TOTAL = 10


@pytest.fixture(scope="module")
def review_setup():
    session: Session = SessionLocal()
    default_pw = hash_password("SiteSense@2026")
    suffix = uuid.uuid4().hex[:6]

    # Shared company: privileged users (admin/manager/supervisor) are now
    # fail-closed denied when no company scope can be resolved, so bind all
    # fixture users and both sites to one tenant company.
    company = Company(
        name=f"Review Flow Co {suffix}",
        code=f"RFC{suffix.upper()}",
    )
    session.add(company)
    session.flush()

    admin = User(
        name="Admin ReviewFlow",
        email=f"revflow_admin_{suffix}@sitesense.io",
        role="admin",
        password_hash=default_pw,
        company_id=company.id,
    )
    manager = User(
        name="Manager ReviewFlow",
        email=f"revflow_mgr_{suffix}@sitesense.io",
        role="manager",
        password_hash=default_pw,
        company_id=company.id,
    )
    supervisor = User(
        name="Supervisor ReviewFlow",
        email=f"revflow_sup_{suffix}@sitesense.io",
        role="supervisor",
        password_hash=default_pw,
        company_id=company.id,
    )
    reviewer_a = User(
        name="Reviewer Alpha",
        email=f"revflow_rev_a_{suffix}@sitesense.io",
        role="reviewer",
        password_hash=default_pw,
        company_id=company.id,
    )
    reviewer_b = User(
        name="Reviewer Beta",
        email=f"revflow_rev_b_{suffix}@sitesense.io",
        role="reviewer",
        password_hash=default_pw,
        company_id=company.id,
    )
    field_user = User(
        name="Field ReviewFlow",
        email=f"revflow_fld_{suffix}@sitesense.io",
        role="field",
        password_hash=default_pw,
        company_id=company.id,
    )

    site_a = Site(
        name=f"Review Flow Alpha {suffix}",
        type="warehouse",
        location="Alpha Depot",
        company_id=company.id,
    )
    site_b = Site(
        name=f"Review Flow Beta {suffix}",
        type="warehouse",
        location="Beta Depot",
        company_id=company.id,
    )

    session.add_all(
        [admin, manager, supervisor, reviewer_a, reviewer_b, field_user, site_a, site_b]
    )
    session.flush()

    reviewer_a.site_id = site_a.id
    reviewer_b.site_id = site_b.id

    rule = Rule(
        name=f"Review Flow Rule {suffix}",
        description="Verify helmet is fastened",
        rule_type="required_object",
        parameters={"required": ["helmet"]},
        policy_ref="Clause 9.1",
        severity="high",
    )
    session.add(rule)
    session.flush()

    insp_a = Inspection(
        site_id=site_a.id,
        user_id=field_user.id,
        status="completed",
        summary="Alpha audit",
    )
    insp_b = Inspection(
        site_id=site_b.id,
        user_id=field_user.id,
        status="completed",
        summary="Beta audit",
    )
    session.add_all([insp_a, insp_b])
    session.flush()

    def make_finding(reason: str, status: str = "review", site_inspection=insp_a):
        return Finding(
            inspection_id=site_inspection.id,
            rule_id=rule.id,
            status=status,
            evidence_ids=[f"evd-{suffix}"],
            reasoning=reason,
            severity="high",
        )

    f_accept = make_finding("Helmet strap unclear")
    f_correct = make_finding("Missing vest detection")
    f_reject = make_finding("False positive on pallet")
    f_fail = make_finding("Awaiting failed-decision probe")
    f_dup = make_finding("Awaiting duplicate probe")
    f_done = make_finding("Already resolved", status="pass")
    f_other = make_finding("Beta site finding", site_inspection=insp_b)

    media_a = Media(
        inspection_id=insp_a.id,
        path=f"media/alpha-{suffix}.jpg",
        type="image",
        file_name="alpha.jpg",
    )
    media_b = Media(
        inspection_id=insp_b.id,
        path=f"media/beta-{suffix}.jpg",
        type="image",
        file_name="beta.jpg",
    )
    session.add_all(
        [
            f_accept,
            f_correct,
            f_reject,
            f_fail,
            f_dup,
            f_done,
            f_other,
            media_a,
            media_b,
        ]
    )
    session.flush()

    def make_extraction(field_name: str, value: str, status: str, media=media_a):
        return Extraction(
            media_id=media.id,
            field_name=field_name,
            value=value,
            confidence=0.72,
            status=status,
        )

    e_accept = make_extraction("permit_expiry", "2026-12-31", "pending_review")
    e_correct = make_extraction("vendor", "Acme Ltd", "pending_review")
    e_reject = make_extraction("delivery_note_no", "DN-0001", "pending_review")
    e_done = make_extraction("site_code", "ALPHA-1", "approved")
    e_other = make_extraction("permit_expiry", "2027-01-31", "pending_review", media=media_b)

    def make_detection(class_name: str, confidence: float, media=media_a):
        return Detection(
            media_id=media.id,
            class_name=class_name,
            confidence=confidence,
            zone="Line A",
        )

    d_low = make_detection("safety_helmet", 0.42)
    d_decision = make_detection("fire_extinguisher", 0.35)
    d_high = make_detection("person", 0.93)
    d_reviewed = make_detection("pallet", 0.31)
    d_other = make_detection("person", 0.28, media=media_b)

    session.add_all(
        [e_accept, e_correct, e_reject, e_done, e_other,
         d_low, d_decision, d_high, d_reviewed, d_other]
    )
    session.flush()

    # A detection that already carries an audit record must never reappear.
    seed_review_a = Review(
        item_type="detection",
        item_id=d_reviewed.id,
        inspection_id=insp_a.id,
        original_value={"confidence": 0.31},
        action="accepted",
        reviewer_id=reviewer_a.id,
        reviewer_notes="Previously reviewed detection",
    )
    seed_review_b = Review(
        item_type="finding",
        item_id=f_other.id,
        inspection_id=insp_b.id,
        original_value={},
        action="rejected",
        reviewer_id=reviewer_b.id,
        reviewer_notes="Beta site history entry",
    )
    session.add_all([seed_review_a, seed_review_b])
    session.commit()

    data = {
        "company": company,
        "admin": admin,
        "manager": manager,
        "supervisor": supervisor,
        "reviewer_a": reviewer_a,
        "reviewer_b": reviewer_b,
        "field_user": field_user,
        "site_a": site_a,
        "site_b": site_b,
        "insp_a": insp_a,
        "insp_b": insp_b,
        "rule": rule,
        "media_a": media_a,
        "media_b": media_b,
        "findings": {
            "accept": f_accept,
            "correct": f_correct,
            "reject": f_reject,
            "fail": f_fail,
            "dup": f_dup,
            "done": f_done,
            "other": f_other,
        },
        "extractions": {
            "accept": e_accept,
            "correct": e_correct,
            "reject": e_reject,
            "done": e_done,
            "other": e_other,
        },
        "detections": {
            "low": d_low,
            "decision": d_decision,
            "high": d_high,
            "reviewed": d_reviewed,
            "other": d_other,
        },
        "seed_reviews": {"a": seed_review_a, "b": seed_review_b},
        "tokens": {
            "admin": create_access_token(admin.id, admin.email, admin.role),
            "manager": create_access_token(manager.id, manager.email, manager.role),
            "supervisor": create_access_token(
                supervisor.id, supervisor.email, supervisor.role
            ),
            "reviewer_a": create_access_token(
                reviewer_a.id, reviewer_a.email, reviewer_a.role
            ),
            "reviewer_b": create_access_token(
                reviewer_b.id, reviewer_b.email, reviewer_b.role
            ),
            "field": create_access_token(
                field_user.id, field_user.email, field_user.role
            ),
        },
    }

    yield data

    cleanup = SessionLocal()
    try:
        item_ids = [item.id for item in data["findings"].values()]
        item_ids += [item.id for item in data["extractions"].values()]
        item_ids += [item.id for item in data["detections"].values()]
        user_ids = [
            admin.id,
            manager.id,
            supervisor.id,
            reviewer_a.id,
            reviewer_b.id,
            field_user.id,
        ]
        media_ids = [media_a.id, media_b.id]
        inspection_ids = [insp_a.id, insp_b.id]
        site_ids = [site_a.id, site_b.id]

        cleanup.query(Review).filter(
            or_(Review.item_id.in_(item_ids), Review.reviewer_id.in_(user_ids))
        ).delete(synchronize_session=False)
        cleanup.query(Detection).filter(
            Detection.media_id.in_(media_ids)
        ).delete(synchronize_session=False)
        cleanup.query(Extraction).filter(
            Extraction.media_id.in_(media_ids)
        ).delete(synchronize_session=False)
        cleanup.query(Finding).filter(
            Finding.inspection_id.in_(inspection_ids)
        ).delete(synchronize_session=False)
        cleanup.query(Media).filter(Media.id.in_(media_ids)).delete(
            synchronize_session=False
        )
        cleanup.query(Inspection).filter(
            Inspection.id.in_(inspection_ids)
        ).delete(synchronize_session=False)
        cleanup.query(Rule).filter(Rule.id == rule.id).delete(synchronize_session=False)
        cleanup.query(User).filter(User.id.in_(user_ids)).update(
            {User.site_id: None}, synchronize_session=False
        )
        cleanup.query(Site).filter(Site.id.in_(site_ids)).delete(
            synchronize_session=False
        )
        cleanup.query(User).filter(User.id.in_(user_ids)).delete(
            synchronize_session=False
        )
        cleanup.query(Company).filter(Company.id == company.id).delete(
            synchronize_session=False
        )
        cleanup.commit()
    finally:
        cleanup.close()
        session.close()


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _get_queue(client: TestClient, token: str, **params) -> dict:
    response = client.get(QUEUE_URL, headers=_headers(token), params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _submit(client: TestClient, token: str, payload: dict):
    return client.post(REVIEWS_URL, headers=_headers(token), json=payload)


def _ids(queue: dict) -> set:
    return {item["id"] for item in queue["items"]}


# ---------------------------------------------------------------------------
# Queue contents
# ---------------------------------------------------------------------------
def test_queue_contains_pending_finding(client: TestClient, review_setup):
    queue = _get_queue(client, review_setup["tokens"]["admin"], limit=100)
    item = next(
        (i for i in queue["items"] if i["id"] == str(review_setup["findings"]["accept"].id)),
        None,
    )

    assert item is not None
    assert item["item_type"] == "finding"
    assert item["inspection_id"] == str(review_setup["insp_a"].id)
    assert item["site_id"] == str(review_setup["site_a"].id)
    assert item["severity"] == "high"

    # A finding that already resolved must not be queued again.
    assert str(review_setup["findings"]["done"].id) not in _ids(queue)


def test_queue_contains_pending_extraction(client: TestClient, review_setup):
    queue = _get_queue(client, review_setup["tokens"]["admin"], limit=100)
    item = next(
        (
            i
            for i in queue["items"]
            if i["id"] == str(review_setup["extractions"]["accept"].id)
        ),
        None,
    )

    assert item is not None
    assert item["item_type"] == "extraction"
    assert item["confidence_score"] == pytest.approx(0.72)
    assert item["inspection_id"] == str(review_setup["insp_a"].id)
    assert item["site_id"] == str(review_setup["site_a"].id)
    assert str(review_setup["extractions"]["done"].id) not in _ids(queue)


def test_queue_contains_low_confidence_detection(client: TestClient, review_setup):
    queue = _get_queue(client, review_setup["tokens"]["admin"], limit=100)
    item = next(
        (
            i
            for i in queue["items"]
            if i["id"] == str(review_setup["detections"]["low"].id)
        ),
        None,
    )

    assert item is not None
    assert item["item_type"] == "detection"
    assert item["confidence_score"] == pytest.approx(0.42)
    assert item["inspection_id"] == str(review_setup["insp_a"].id)
    assert item["site_id"] == str(review_setup["site_a"].id)
    # The source media reference is required by the review UI image preview.
    assert item["original_payload"]["media_id"] == str(review_setup["media_a"].id)
    # High-confidence detections stay out of the queue.
    assert str(review_setup["detections"]["high"].id) not in _ids(queue)


def test_reviewed_detection_does_not_reappear(client: TestClient, review_setup):
    queue = _get_queue(client, review_setup["tokens"]["admin"], limit=100)
    assert str(review_setup["detections"]["reviewed"].id) not in _ids(queue)


def test_queue_is_scoped_to_reviewer_sites(client: TestClient, review_setup):
    queue_a = _get_queue(client, review_setup["tokens"]["reviewer_a"], limit=100)
    ids_a = _ids(queue_a)

    assert str(review_setup["findings"]["accept"].id) in ids_a
    assert str(review_setup["findings"]["other"].id) not in ids_a
    assert str(review_setup["extractions"]["other"].id) not in ids_a
    assert str(review_setup["detections"]["other"].id) not in ids_a
    assert {item["site_id"] for item in queue_a["items"]} == {
        str(review_setup["site_a"].id)
    }

    queue_b = _get_queue(client, review_setup["tokens"]["reviewer_b"], limit=100)
    ids_b = _ids(queue_b)

    assert str(review_setup["findings"]["other"].id) in ids_b
    assert str(review_setup["findings"]["accept"].id) not in ids_b
    assert {item["site_id"] for item in queue_b["items"]} == {
        str(review_setup["site_b"].id)
    }


def test_review_roles_match_established_policy(client: TestClient, review_setup):
    for role in ("admin", "manager", "supervisor", "reviewer_a"):
        assert _get_queue(client, review_setup["tokens"][role])["items"] is not None

    denied = client.get(QUEUE_URL, headers=_headers(review_setup["tokens"]["field"]))
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"


def test_pagination_reports_accurate_totals(client: TestClient, review_setup):
    token = review_setup["tokens"]["reviewer_a"]

    full = _get_queue(client, token, limit=100)
    assert full["total"] == SITE_A_PENDING_TOTAL
    assert len(full["items"]) == SITE_A_PENDING_TOTAL

    first = _get_queue(client, token, limit=4, offset=0)
    second = _get_queue(client, token, limit=4, offset=4)
    third = _get_queue(client, token, limit=100, offset=8)

    assert first["total"] == second["total"] == third["total"] == full["total"]
    assert len(first["items"]) == 4
    assert len(second["items"]) == 4
    assert len(third["items"]) == 2

    seen = _ids(first) | _ids(second) | _ids(third)
    assert len(seen) == full["total"]
    assert seen == _ids(full)

    past_end = _get_queue(client, token, limit=100, offset=full["total"])
    assert past_end["items"] == []
    assert past_end["total"] == full["total"]


# ---------------------------------------------------------------------------
# Decision validation
# ---------------------------------------------------------------------------
def test_missing_target_is_rejected(client: TestClient, review_setup):
    response = _submit(
        client,
        review_setup["tokens"]["admin"],
        {"item_type": "finding", "item_id": str(uuid.uuid4()), "action": "accepted"},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_unknown_item_type_and_action_are_rejected(
    client: TestClient, review_setup
):
    bad_type = _submit(
        client,
        review_setup["tokens"]["admin"],
        {"item_type": "widget", "item_id": str(uuid.uuid4()), "action": "accepted"},
    )
    assert bad_type.status_code == 400

    bad_action = _submit(
        client,
        review_setup["tokens"]["admin"],
        {
            "item_type": "finding",
            "item_id": str(review_setup["findings"]["accept"].id),
            "action": "banana",
        },
    )
    assert bad_action.status_code == 400

    # Validation happens before anything is written.
    db = SessionLocal()
    try:
        leaked = (
            db.query(Review)
            .filter(
                or_(
                    Review.action == "banana",
                    Review.item_type == "widget",
                )
            )
            .count()
        )
        assert leaked == 0
    finally:
        db.close()


def test_mismatched_inspection_id_is_rejected(client: TestClient, review_setup):
    response = _submit(
        client,
        review_setup["tokens"]["admin"],
        {
            "item_type": "finding",
            "item_id": str(review_setup["findings"]["accept"].id),
            "inspection_id": str(uuid.uuid4()),
            "action": "accepted",
        },
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"

    db = SessionLocal()
    try:
        assert (
            db.query(Review)
            .filter(
                Review.item_id == review_setup["findings"]["accept"].id,
                Review.reviewer_id == review_setup["admin"].id,
            )
            .count()
            == 0
        )
    finally:
        db.close()


def test_reviewer_cannot_decide_item_outside_their_sites(
    client: TestClient, review_setup
):
    response = _submit(
        client,
        review_setup["tokens"]["reviewer_b"],
        {
            "item_type": "finding",
            "item_id": str(review_setup["findings"]["accept"].id),
            "action": "accepted",
        },
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"

    db = SessionLocal()
    try:
        assert (
            db.query(Review)
            .filter(
                Review.item_id == review_setup["findings"]["accept"].id,
                Review.reviewer_id == review_setup["reviewer_b"].id,
            )
            .count()
            == 0
        )
        finding = (
            db.query(Finding)
            .filter(Finding.id == review_setup["findings"]["accept"].id)
            .one()
        )
        assert finding.status == "review"
    finally:
        db.close()


def test_duplicate_decision_is_rejected(client: TestClient, review_setup):
    payload = {
        "item_type": "finding",
        "item_id": str(review_setup["findings"]["dup"].id),
        "action": "accepted",
        "reviewer_notes": "First submission",
    }

    first = _submit(client, review_setup["tokens"]["admin"], payload)
    assert first.status_code == 201

    second = _submit(client, review_setup["tokens"]["admin"], payload)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "CONFLICT"


# ---------------------------------------------------------------------------
# Target state updates
# ---------------------------------------------------------------------------
def test_accepted_finding_moves_to_pass(client: TestClient, review_setup):
    response = _submit(
        client,
        review_setup["tokens"]["admin"],
        {
            "item_type": "finding",
            "item_id": str(review_setup["findings"]["accept"].id),
            "action": "accepted",
            "reviewer_notes": "Verified acceptable",
        },
    )

    assert response.status_code == 201
    assert response.json()["action"] == "accepted"
    assert response.json()["inspection_id"] == str(review_setup["insp_a"].id)

    db = SessionLocal()
    try:
        finding = db.query(Finding).filter(
            Finding.id == review_setup["findings"]["accept"].id
        ).one()
        assert finding.status == "pass"

        audit = db.query(Review).filter(
            Review.item_id == finding.id,
            Review.reviewer_id == review_setup["admin"].id,
        ).one()
        assert audit.action == "accepted"
        assert audit.inspection_id == review_setup["insp_a"].id
        assert audit.corrected_value is None
    finally:
        db.close()


def test_corrected_finding_stores_reviewer_amendments(
    client: TestClient, review_setup
):
    response = _submit(
        client,
        review_setup["tokens"]["admin"],
        {
            "item_type": "finding",
            "item_id": str(review_setup["findings"]["correct"].id),
            "action": "corrected",
            "corrected_value": {
                "severity": "critical",
                "reasoning": "Amended by human reviewer",
            },
        },
    )
    assert response.status_code == 201

    db = SessionLocal()
    try:
        finding = db.query(Finding).filter(
            Finding.id == review_setup["findings"]["correct"].id
        ).one()
        assert finding.status == "fail"
        assert finding.severity == "critical"
        assert finding.reasoning == "Amended by human reviewer"
    finally:
        db.close()


def test_rejected_finding_is_not_recorded_as_corrected(
    client: TestClient, review_setup
):
    response = _submit(
        client,
        review_setup["tokens"]["admin"],
        {
            "item_type": "finding",
            "item_id": str(review_setup["findings"]["reject"].id),
            "action": "rejected",
            "reviewer_notes": "False positive",
        },
    )
    assert response.status_code == 201
    assert response.json()["action"] == "rejected"

    db = SessionLocal()
    try:
        finding = db.query(Finding).filter(
            Finding.id == review_setup["findings"]["reject"].id
        ).one()
        assert finding.status == "fail"
        assert finding.severity == "high"

        audit = db.query(Review).filter(Review.item_id == finding.id).one()
        assert audit.action == "rejected"
        assert audit.corrected_value is None
    finally:
        db.close()


def test_extraction_actions_update_distinct_states(
    client: TestClient, review_setup
):
    token = review_setup["tokens"]["admin"]
    extractions = review_setup["extractions"]

    accepted = _submit(
        client,
        token,
        {"item_type": "extraction", "item_id": str(extractions["accept"].id),
         "action": "accepted"},
    )
    corrected = _submit(
        client,
        token,
        {"item_type": "extraction", "item_id": str(extractions["correct"].id),
         "action": "corrected", "corrected_value": {"value": "Acme Corporation"}},
    )
    rejected = _submit(
        client,
        token,
        {"item_type": "extraction", "item_id": str(extractions["reject"].id),
         "action": "rejected", "reviewer_notes": "Garbage OCR"},
    )

    assert accepted.status_code == 201
    assert corrected.status_code == 201
    assert rejected.status_code == 201

    db = SessionLocal()
    try:
        def load(key):
            return (
                db.query(Extraction)
                .filter(Extraction.id == extractions[key].id)
                .one()
            )

        accepted_row = load("accept")
        corrected_row = load("correct")
        rejected_row = load("reject")

        assert accepted_row.status == "approved"
        assert accepted_row.reviewed_by == review_setup["admin"].id

        assert corrected_row.status == "corrected"
        assert corrected_row.value == "Acme Corporation"

        # A rejection must never be silently stored as a correction.
        assert rejected_row.status == "rejected"
        assert rejected_row.value == "DN-0001"
    finally:
        db.close()


def test_detection_decision_is_persisted_and_leaves_the_queue(
    client: TestClient, review_setup
):
    token = review_setup["tokens"]["admin"]
    detection = review_setup["detections"]["decision"]

    response = _submit(
        client,
        token,
        {
            "item_type": "detection",
            "item_id": str(detection.id),
            "action": "accepted",
            "reviewer_notes": "Confirmed object",
        },
    )
    assert response.status_code == 201
    assert response.json()["action"] == "accepted"

    db = SessionLocal()
    try:
        audit = db.query(Review).filter(Review.item_id == detection.id).one()
        assert audit.item_type == "detection"
        assert audit.inspection_id == review_setup["insp_a"].id
        assert audit.reviewer_id == review_setup["admin"].id
    finally:
        db.close()

    queue = _get_queue(client, token, limit=100)
    assert str(detection.id) not in _ids(queue)


def test_failed_decision_leaves_no_partial_records(
    client: TestClient, review_setup, monkeypatch
):
    def _boom(*args, **kwargs):
        raise RuntimeError("forced target update failure")

    monkeypatch.setattr(ReviewService, "_apply_decision", _boom)

    # The failure must surface (either re-raised by the test client or as a
    # 500 response) without leaving a partial audit row or entity update.
    try:
        response = _submit(
            client,
            review_setup["tokens"]["admin"],
            {
                "item_type": "finding",
                "item_id": str(review_setup["findings"]["fail"].id),
                "action": "accepted",
            },
        )
    except RuntimeError:
        pass
    else:
        assert response.status_code == 500

    monkeypatch.undo()

    db = SessionLocal()
    try:
        finding = db.query(Finding).filter(
            Finding.id == review_setup["findings"]["fail"].id
        ).one()
        assert finding.status == "review"
        assert (
            db.query(Review)
            .filter(Review.item_id == review_setup["findings"]["fail"].id)
            .count()
            == 0
        )
    finally:
        db.close()


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------
def test_review_history_is_scoped_to_permitted_sites(
    client: TestClient, review_setup
):
    history_a = client.get(
        HISTORY_URL,
        headers=_headers(review_setup["tokens"]["reviewer_a"]),
        params={"limit": 100},
    )
    assert history_a.status_code == 200
    body_a = history_a.json()
    ids_a = {item["id"] for item in body_a["items"]}

    assert str(review_setup["seed_reviews"]["a"].id) in ids_a
    assert str(review_setup["seed_reviews"]["b"].id) not in ids_a
    assert body_a["total"] == len(body_a["items"])

    history_b = client.get(
        HISTORY_URL,
        headers=_headers(review_setup["tokens"]["reviewer_b"]),
        params={"limit": 100},
    )
    assert history_b.status_code == 200
    ids_b = {item["id"] for item in history_b.json()["items"]}

    assert str(review_setup["seed_reviews"]["b"].id) in ids_b
    assert str(review_setup["seed_reviews"]["a"].id) not in ids_b

    history_admin = client.get(
        HISTORY_URL,
        headers=_headers(review_setup["tokens"]["admin"]),
        params={"limit": 100},
    )
    assert history_admin.status_code == 200
    ids_admin = {item["id"] for item in history_admin.json()["items"]}

    assert str(review_setup["seed_reviews"]["a"].id) in ids_admin
    assert str(review_setup["seed_reviews"]["b"].id) in ids_admin


def test_low_confidence_detection_notifies_only_site_reviewer_and_no_smtp(
    client: TestClient, review_setup, monkeypatch
):
    """Low-confidence detections notify the assigned site reviewer & manager via dashboard only (zero SMTP)."""
    import smtplib
    from app.models.system import Notification

    smtp_calls = []

    def _fail_smtp(*args, **kwargs):
        smtp_calls.append((args, kwargs))
        raise AssertionError("SMTP must not be called for operational inspection/review notifications")

    monkeypatch.setattr(smtplib, "SMTP", _fail_smtp)

    db = SessionLocal()
    try:
        insp_a = review_setup["insp_a"]
        reviewer_a = review_setup["reviewer_a"]
        reviewer_b = review_setup["reviewer_b"]
        field_user = review_setup["field_user"]
        manager = review_setup["manager"]

        reviewer_a.company_id = None
        reviewer_b.company_id = None
        insp_a.assigned_to_user_id = field_user.id
        insp_a.assigned_by_user_id = manager.id
        insp_a.status = "in_progress"
        db.merge(insp_a)
        db.commit()

        NotificationService_res = client.post(
            f"/api/v1/inspections/{insp_a.id}/submit",
            headers=_headers(review_setup["tokens"]["field"]),
            json={"notes": "Uploaded evidence; low-confidence detection flagged."},
        )
        assert NotificationService_res.status_code == 200, NotificationService_res.text
        assert NotificationService_res.json()["status"] == "under_review"

        rev_a_notifs = (
            db.query(Notification)
            .filter(
                Notification.user_id == reviewer_a.id,
                Notification.notification_type == "review_needed",
            )
            .all()
        )
        rev_b_notifs = (
            db.query(Notification)
            .filter(
                Notification.user_id == reviewer_b.id,
                Notification.notification_type == "review_needed",
            )
            .all()
        )
        mgr_notifs = (
            db.query(Notification)
            .filter(
                Notification.user_id == manager.id,
                Notification.notification_type == "task_submitted_review",
            )
            .all()
        )
        assert len(rev_a_notifs) >= 1
        assert len(rev_b_notifs) == 0
        assert len(mgr_notifs) >= 1
        assert smtp_calls == []
    finally:
        db.query(Notification).filter(
            Notification.user_id.in_(
                [
                    review_setup["reviewer_a"].id,
                    review_setup["reviewer_b"].id,
                    review_setup["manager"].id,
                ]
            )
        ).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_rejecting_low_confidence_detection_reconciles_finding_pass_rate_and_notifies(
    client: TestClient, review_setup
):
    """Rejecting a false-positive low-confidence detection clears its linked finding, recomputes pass_rate, and notifies inspector/manager."""
    from app.models.system import Notification

    db = SessionLocal()
    try:
        insp_a = review_setup["insp_a"]
        media_a = review_setup["media_a"]
        rule = review_setup["rule"]
        field_user = review_setup["field_user"]
        manager = review_setup["manager"]

        insp_a.assigned_to_user_id = field_user.id
        insp_a.assigned_by_user_id = manager.id
        db.merge(insp_a)
        db.flush()

        low_det = Detection(
            media_id=media_a.id,
            site_id=insp_a.site_id,
            class_name="obstacle",
            confidence=0.41,
            bounding_box=[10.0, 20.0, 50.0, 80.0],
        )
        db.add(low_det)
        db.flush()

        linked_finding = Finding(
            inspection_id=insp_a.id,
            site_id=insp_a.site_id,
            rule_id=rule.id,
            media_id=media_a.id,
            status="fail",
            severity="high",
            evidence_ids=[str(low_det.id)],
            reasoning="Low-confidence obstacle detected.",
        )
        db.add(linked_finding)
        db.commit()
        det_id = str(low_det.id)
        finding_id = linked_finding.id
    finally:
        db.close()

    res = _submit(
        client,
        review_setup["tokens"]["reviewer_a"],
        {
            "item_type": "detection",
            "item_id": det_id,
            "inspection_id": str(review_setup["insp_a"].id),
            "action": "rejected",
            "reviewer_notes": "Shadow artifact, not an obstacle.",
        },
    )
    assert res.status_code == 201, res.text

    detail_res = client.get(
        f"/api/v1/inspections/{review_setup['insp_a'].id}",
        headers=_headers(review_setup["tokens"]["manager"]),
    )
    assert detail_res.status_code == 200, detail_res.text
    detail_json = detail_res.json()
    matched_det = next(d for d in detail_json["detections"] if d["id"] == det_id)
    assert matched_det["review_status"] == "rejected"
    assert matched_det["reviewer_notes"] == "Shadow artifact, not an obstacle."

    matched_finding = next(f for f in detail_json["findings"] if f["id"] == str(finding_id))
    assert matched_finding["status"] == "pass"

    verify_db = SessionLocal()
    try:
        notifs = (
            verify_db.query(Notification)
            .filter(
                Notification.user_id.in_(
                    [
                        review_setup["field_user"].id,
                        review_setup["manager"].id,
                    ]
                ),
                Notification.notification_type == "review_decision",
            )
            .all()
        )
        assert len(notifs) >= 1
    finally:
        verify_db.query(Notification).filter(
            Notification.user_id.in_(
                [
                    review_setup["field_user"].id,
                    review_setup["manager"].id,
                ]
            )
        ).delete(synchronize_session=False)
        verify_db.query(Review).filter(Review.item_id == uuid.UUID(det_id)).delete(
            synchronize_session=False
        )
        verify_db.query(Finding).filter(Finding.id == finding_id).delete(
            synchronize_session=False
        )
        verify_db.query(Detection).filter(Detection.id == uuid.UUID(det_id)).delete(
            synchronize_session=False
        )
        verify_db.commit()
        verify_db.close()


def test_ocr_site_text_entity_appears_in_queue_and_updates_inspection(
    client: TestClient, review_setup
):
    """Low-confidence OCR entities (ocr_entities) appear in Review Queue and reflect Accept/Correct/Reject in inspection detail."""
    from app.models.site_text_intelligence import SiteTextEntity, SiteTextReport

    db = SessionLocal()
    try:
        insp_a = review_setup["insp_a"]
        media_a = review_setup["media_a"]
        report = SiteTextReport(
            site_id=str(insp_a.site_id),
            inspection_id=str(insp_a.id),
            media_name=media_a.filename or "doc_scan.jpg",
            full_text="Tag: EXT-091, Exp: 2026-08",
        )
        db.add(report)
        db.flush()

        ent_correct = SiteTextEntity(
            entity_id=uuid.uuid4(),
            report_id=report.report_id,
            entity_type="serial_number",
            raw_text="EXT-09?",
            normalized_value="EXT-09?",
            confidence=0.44,
            verification_status="needs_review",
        )
        ent_reject = SiteTextEntity(
            entity_id=uuid.uuid4(),
            report_id=report.report_id,
            entity_type="general_text",
            raw_text="noise_smudge",
            normalized_value="noise_smudge",
            confidence=0.31,
            verification_status="needs_review",
        )
        db.add_all([ent_correct, ent_reject])
        db.commit()
        report_id = report.report_id
        correct_id = str(ent_correct.entity_id)
        reject_id = str(ent_reject.entity_id)
    finally:
        db.close()

    try:
        queue = _get_queue(
            client,
            review_setup["tokens"]["reviewer_a"],
            item_type="extraction",
            limit=100,
        )
        q_ids = _ids(queue)
        assert correct_id in q_ids
        assert reject_id in q_ids

        # Reviewer B (other site) does NOT see Site A OCR entities
        queue_b = _get_queue(
            client,
            review_setup["tokens"]["reviewer_b"],
            item_type="extraction",
            limit=100,
        )
        assert correct_id not in _ids(queue_b)

        # Reviewer A corrects first OCR entity & rejects second OCR entity
        c_res = _submit(
            client,
            review_setup["tokens"]["reviewer_a"],
            {
                "item_type": "extraction",
                "item_id": correct_id,
                "inspection_id": str(review_setup["insp_a"].id),
                "action": "corrected",
                "corrected_value": {"field_name": "serial_number", "value": "EXT-091"},
                "reviewer_notes": "Confirmed stencil digits.",
            },
        )
        assert c_res.status_code == 201, c_res.text

        r_res = _submit(
            client,
            review_setup["tokens"]["reviewer_a"],
            {
                "item_type": "extraction",
                "item_id": reject_id,
                "inspection_id": str(review_setup["insp_a"].id),
                "action": "rejected",
                "reviewer_notes": "Smudge artifact.",
            },
        )
        assert r_res.status_code == 201, r_res.text

        detail = client.get(
            f"/api/v1/inspections/{review_setup['insp_a'].id}",
            headers=_headers(review_setup["tokens"]["manager"]),
        )
        assert detail.status_code == 200, detail.text
        exts = {e["id"]: e for e in detail.json()["extractions"]}
        assert exts[correct_id]["status"] == "approved"
        assert exts[correct_id]["value"] == "EXT-091"
        assert exts[reject_id]["status"] == "rejected"
    finally:
        cleanup = SessionLocal()
        try:
            cleanup.query(Review).filter(
                Review.item_id.in_([uuid.UUID(correct_id), uuid.UUID(reject_id)])
            ).delete(synchronize_session=False)
            cleanup.query(SiteTextEntity).filter(
                SiteTextEntity.report_id == report_id
            ).delete(synchronize_session=False)
            cleanup.query(SiteTextReport).filter(
                SiteTextReport.report_id == report_id
            ).delete(synchronize_session=False)
            cleanup.commit()
        finally:
            cleanup.close()
