"""Subscription workflow on the single `subscription` table.

One subscription exists ("SiteSense Subscription", no payment). A company
requests it, a Super Admin approves/rejects it, approval activates the same
row, and Super Admins can later change its dates or revoke it.
"""

import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.logging import get_logger

logger = get_logger("app.subscriptions")
from app.models.subscriptions import (
    APPROVED_STATUSES,
    SINGLE_SUBSCRIPTION_DESCRIPTION,
    SINGLE_SUBSCRIPTION_DURATION_MONTHS,
    SINGLE_SUBSCRIPTION_FEATURES,
    SINGLE_SUBSCRIPTION_NAME,
    SINGLE_SUBSCRIPTION_PLAN_ID,
    Subscription,
)
from app.models.users_sites import Company, User
from app.schemas.subscriptions import (
    CompanySubscriptionResponse,
    SubscriptionActorSummary,
    SubscriptionApproveInput,
    SubscriptionCurrentResponse,
    SubscriptionDatesUpdateInput,
    SubscriptionPlanResponse,
    SubscriptionRejectInput,
    SubscriptionRequestCreate,
    SubscriptionRequestResponse,
    SubscriptionRevokeInput,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _today() -> date:
    return _utcnow().date()


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()


def _add_months(start: date, months: int) -> date:
    month_index = (start.year * 12 + (start.month - 1)) + int(months)
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    if month == 12:
        next_month_first = date(year + 1, 1, 1)
    else:
        next_month_first = date(year, month + 1, 1)
    last_day = (next_month_first - date(year, month, 1)).days
    return date(year, month, min(start.day, last_day))


def _actor(user: Optional[User]) -> SubscriptionActorSummary:
    if user is None:
        return SubscriptionActorSummary()
    return SubscriptionActorSummary(id=str(user.id), name=user.name, email=user.email)


def _single_plan_response(name: Optional[str] = None) -> SubscriptionPlanResponse:
    return SubscriptionPlanResponse(
        id=str(SINGLE_SUBSCRIPTION_PLAN_ID),
        name=name or SINGLE_SUBSCRIPTION_NAME,
        description=SINGLE_SUBSCRIPTION_DESCRIPTION,
        price=0,
        billingCycle="yearly",
        maxUsers=None,
        maxSites=None,
        features=list(SINGLE_SUBSCRIPTION_FEATURES),
        durationMonths=SINGLE_SUBSCRIPTION_DURATION_MONTHS,
        isActive=True,
    )


def _subscription_response(row: Subscription) -> CompanySubscriptionResponse:
    return CompanySubscriptionResponse(
        id=str(row.id),
        companyId=str(row.company_id),
        planId=str(SINGLE_SUBSCRIPTION_PLAN_ID),
        planName=row.plan_name or SINGLE_SUBSCRIPTION_NAME,
        requestId=str(row.id),
        status=row.status,
        billingCycle=row.billing_cycle or "yearly",
        startDate=_iso(row.start_date) or "",
        endDate=_iso(row.end_date) or "",
        approvedBy=_actor(row.approver) if row.approved_by else None,
        revokedAt=_iso(row.revoked_at),
        revokedBy=_actor(row.revoker) if row.revoked_by else None,
        revocationReason=row.revocation_reason,
        createdAt=_iso(row.created_at),
        updatedAt=_iso(row.updated_at),
    )


def _request_status(row: Subscription) -> str:
    """Map the stored lifecycle status to the request status the API has always exposed."""
    return "approved" if row.status in APPROVED_STATUSES else row.status


def _request_response(
    row: Subscription,
    previous_subscription: Optional[Subscription] = None,
) -> SubscriptionRequestResponse:
    company = row.company
    is_approved = row.status in APPROVED_STATUSES
    return SubscriptionRequestResponse(
        id=str(row.id),
        companyId=str(row.company_id),
        companyName=company.name if company else "",
        companyCode=company.code if company else None,
        requestedPlanId=str(SINGLE_SUBSCRIPTION_PLAN_ID),
        planName=row.plan_name or SINGLE_SUBSCRIPTION_NAME,
        plan=_single_plan_response(row.plan_name),
        billingCycle=row.billing_cycle or "yearly",
        requestedDurationMonths=row.requested_duration_months,
        comments=row.comments,
        status=_request_status(row),
        requestedBy=_actor(row.requester),
        reviewedBy=_actor(row.reviewer) if row.reviewed_by else None,
        reviewedAt=_iso(row.reviewed_at),
        rejectionReason=row.rejection_reason,
        internalReviewNote=row.internal_review_note,
        history=list(row.history or []),
        subscription=_subscription_response(row) if is_approved else None,
        previousSubscription=(
            _subscription_response(previous_subscription) if previous_subscription else None
        ),
        createdAt=_iso(row.created_at),
        updatedAt=_iso(row.updated_at),
    )


def _company_for_user(user: User) -> Company:
    """Resolve the caller's company from the authenticated session — never from input."""
    if (user.role or "").lower() == "super_admin":
        raise ForbiddenError(
            message="Super Admins do not own a company subscription. Use the platform endpoints."
        )
    if not user.company_id:
        raise ForbiddenError(
            message="Your account is not associated with a company, so no subscription can be accessed."
        )
    company = user.company
    if company is None:
        raise ForbiddenError(message="Your company could not be resolved from your account.")
    return company


def _require_company_admin(user: User) -> Company:
    company = _company_for_user(user)
    if (user.role or "").lower() != "admin":
        raise ForbiddenError(
            message="Only a Company Admin can submit a subscription request.",
            detail={"user_role": user.role},
        )
    return company


def _record_audit(
    db: Session,
    *,
    action: str,
    actor: User,
    company: Optional[Company],
    subscription_id: Optional[uuid.UUID],
    details: Dict[str, Any],
) -> None:
    merged: Dict[str, Any] = {
        "category": "subscriptions",
        "companyId": str(company.id) if company else None,
        "companyName": company.name if company else None,
    }
    merged.update(details)
    logger.info(
        "Subscription event action=%s subscription_id=%s actor=%s details=%s",
        action,
        subscription_id,
        getattr(actor, "id", None),
        merged,
    )


def _rows_for_company(db: Session, company_id: uuid.UUID) -> List[Subscription]:
    return (
        db.query(Subscription)
        .filter(Subscription.company_id == company_id)
        .order_by(Subscription.created_at.desc())
        .all()
    )


def _expire_if_needed(db: Session, row: Subscription) -> bool:
    """Flip an active row past its end date to expired (exactly once). Returns True if flipped."""
    if row.status == "active" and row.end_date is not None and row.end_date < _today():
        prev = row.status
        row.status = "expired"
        actor = row.approver or row.requester
        if actor is not None:
            _record_audit(
                db,
                action="subscription_expired",
                actor=actor,
                company=row.company,
                subscription_id=row.id,
                details={
                    "subscriptionId": str(row.id),
                    "fromStatus": prev,
                    "toStatus": "expired",
                    "endDate": _iso(row.end_date),
                },
            )
        db.flush()
        return True
    return False


class SubscriptionService:
    """Company-side and platform-side subscription operations (single table)."""

    # ------------------------------- Plans -------------------------------
    @classmethod
    def list_plans(cls, db: Session, *, active_only: bool = True) -> List[SubscriptionPlanResponse]:
        # There is only one subscription; it is not stored as selectable plans.
        return [_single_plan_response()]

    # ---------------------------- Company side ----------------------------
    @classmethod
    def get_current(cls, db: Session, user: User) -> SubscriptionCurrentResponse:
        company = _company_for_user(user)
        rows = _rows_for_company(db, company.id)
        for row in rows:
            _expire_if_needed(db, row)
        active = next((r for r in rows if r.status == "active"), None)
        latest_approved = next((r for r in rows if r.status in APPROVED_STATUSES), None)
        pending = next((r for r in rows if r.status == "pending"), None)
        latest = rows[0] if rows else None

        if active is not None:
            status = "active"
        elif pending is not None:
            status = "pending"
        elif latest_approved is not None and latest_approved.status == "expired":
            status = "expired"
        elif latest_approved is not None and latest_approved.status == "revoked":
            status = "revoked"
        elif latest is not None and latest.status == "rejected":
            status = "rejected"
        else:
            status = "free"
        db.commit()  # persist a lazy expiry transition if one occurred
        return SubscriptionCurrentResponse(
            status=status,  # type: ignore[arg-type]
            companyId=str(company.id),
            companyName=company.name,
            subscription=_subscription_response(latest_approved) if latest_approved else None,
            pendingRequest=_request_response(pending) if pending else None,
            latestRequest=_request_response(latest) if latest else None,
        )

    @classmethod
    def list_my_requests(cls, db: Session, user: User) -> List[SubscriptionRequestResponse]:
        company = _company_for_user(user)
        rows = _rows_for_company(db, company.id)
        return [_request_response(r) for r in rows]

    @classmethod
    def create_request(
        cls, db: Session, user: User, payload: SubscriptionRequestCreate
    ) -> SubscriptionRequestResponse:
        company = _require_company_admin(user)
        duration = payload.requestedDurationMonths or SINGLE_SUBSCRIPTION_DURATION_MONTHS

        existing_pending = (
            db.query(Subscription)
            .filter(
                Subscription.company_id == company.id,
                Subscription.status == "pending",
            )
            .first()
        )
        if existing_pending is not None:
            raise ConflictError(
                message="A subscription request is already pending for your company."
            )

        now = _utcnow()
        row = Subscription(
            company_id=company.id,
            plan_name=SINGLE_SUBSCRIPTION_NAME,
            requested_by=user.id,
            billing_cycle=payload.billingCycle or "yearly",
            requested_duration_months=duration,
            comments=(payload.comments.strip() if payload.comments and payload.comments.strip() else None),
            status="pending",
            history=[
                {
                    "id": f"{uuid.uuid4()}",
                    "date": now.date().isoformat(),
                    "type": "submitted",
                    "message": f"Subscription request submitted for '{SINGLE_SUBSCRIPTION_NAME}'.",
                }
            ],
        )
        db.add(row)
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError(
                message="A subscription request is already pending for your company."
            ) from exc
        _record_audit(
            db,
            action="subscription_request_created",
            actor=user,
            company=company,
            subscription_id=row.id,
            details={
                "planId": str(SINGLE_SUBSCRIPTION_PLAN_ID),
                "planName": SINGLE_SUBSCRIPTION_NAME,
                "billingCycle": row.billing_cycle,
                "requestedDurationMonths": duration,
                "fromStatus": None,
                "toStatus": "pending",
            },
        )
        db.commit()
        db.refresh(row)
        return _request_response(row)

    # ---------------------------- Platform side ----------------------------
    @classmethod
    def _load_for_review(cls, db: Session, subscription_id: uuid.UUID) -> Subscription:
        # Lock only the subscription row (FOR UPDATE + outer joins is invalid in PostgreSQL).
        row = (
            db.query(Subscription)
            .filter(Subscription.id == subscription_id)
            .with_for_update(of=Subscription)
            .first()
        )
        if row is None:
            raise NotFoundError(message="Subscription request not found.")
        return row

    @classmethod
    def list_platform_requests(
        cls, db: Session, *, status: Optional[str] = None
    ) -> List[SubscriptionRequestResponse]:
        query = db.query(Subscription)
        if status:
            api_status = "approved" if status in APPROVED_STATUSES else status
            if api_status == "approved":
                query = query.filter(Subscription.status.in_(APPROVED_STATUSES))
            else:
                query = query.filter(Subscription.status == api_status)
        rows = query.order_by(Subscription.created_at.desc()).all()
        return [_request_response(r) for r in rows]

    @classmethod
    def get_platform_request(
        cls, db: Session, subscription_id: uuid.UUID
    ) -> SubscriptionRequestResponse:
        row = db.query(Subscription).filter(Subscription.id == subscription_id).first()
        if row is None:
            raise NotFoundError(message="Subscription request not found.")
        previous = next(
            (r for r in _rows_for_company(db, row.company_id)
             if r.id != row.id and r.status in APPROVED_STATUSES),
            None,
        )
        return _request_response(row, previous)

    @classmethod
    def approve_request(
        cls,
        db: Session,
        actor: User,
        subscription_id: uuid.UUID,
        payload: SubscriptionApproveInput,
    ) -> SubscriptionRequestResponse:
        row = cls._load_for_review(db, subscription_id)
        if row.status != "pending":
            raise ConflictError(
                message=f"Only a pending subscription request can be approved (current status: {_request_status(row)})."
            )
        billing_cycle = payload.billingCycle or row.billing_cycle or "yearly"
        start = payload.startDate
        duration = row.requested_duration_months or SINGLE_SUBSCRIPTION_DURATION_MONTHS
        end = payload.endDate or _add_months(start, duration)
        if end <= start:
            raise BadRequestError(message="Subscription end date must be after the start date.")

        company = row.company
        previous_active = next(
            (r for r in _rows_for_company(db, row.company_id)
             if r.id != row.id and r.status == "active"),
            None,
        )
        now = _utcnow()
        history = list(row.history or [])
        history.append(
            {
                "id": str(uuid.uuid4()),
                "date": now.date().isoformat(),
                "type": "status_change",
                "fromStatus": "pending",
                "toStatus": "approved",
                "message": f"Approved ({billing_cycle}), {start.isoformat()} to {end.isoformat()}.",
            }
        )
        row.billing_cycle = billing_cycle
        row.reviewed_by = actor.id
        row.reviewed_at = now
        row.rejection_reason = None
        row.approved_by = actor.id
        row.start_date = start
        row.end_date = end
        if payload.internalReviewNote is not None:
            row.internal_review_note = payload.internalReviewNote.strip() or None
        row.history = history

        if previous_active is not None:
            # Flush the supersede BEFORE activating this row: both are updates
            # to the same table, and activating first would momentarily violate
            # the one-active-per-company partial unique index.
            previous_active.status = "superseded"
            db.flush()
        row.status = "active" if end >= _today() else "expired"

        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError(
                message="This subscription request could not be activated because of a conflicting subscription record."
            ) from exc

        _record_audit(
            db,
            action="subscription_request_approved",
            actor=actor,
            company=company,
            subscription_id=row.id,
            details={
                "planId": str(SINGLE_SUBSCRIPTION_PLAN_ID),
                "planName": SINGLE_SUBSCRIPTION_NAME,
                "billingCycle": billing_cycle,
                "fromStatus": "pending",
                "toStatus": "approved",
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
                "subscriptionId": str(row.id),
            },
        )
        _record_audit(
            db,
            action="subscription_activated",
            actor=actor,
            company=company,
            subscription_id=row.id,
            details={
                "planId": str(SINGLE_SUBSCRIPTION_PLAN_ID),
                "planName": SINGLE_SUBSCRIPTION_NAME,
                "subscriptionId": str(row.id),
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
            },
        )
        if previous_active is not None:
            _record_audit(
                db,
                action="subscription_plan_changed",
                actor=actor,
                company=company,
                subscription_id=row.id,
                details={
                    "subscriptionId": str(row.id),
                    "previousSubscriptionId": str(previous_active.id),
                    "fromStatus": "active",
                    "toStatus": "superseded",
                },
            )
        db.commit()
        db.refresh(row)
        return _request_response(row, previous_active)

    @classmethod
    def reject_request(
        cls,
        db: Session,
        actor: User,
        subscription_id: uuid.UUID,
        payload: SubscriptionRejectInput,
    ) -> SubscriptionRequestResponse:
        reason = (payload.rejectionReason or "").strip()
        if not reason:
            raise BadRequestError(message="A rejection reason is required.")
        row = cls._load_for_review(db, subscription_id)
        if row.status != "pending":
            raise ConflictError(
                message=f"Only a pending subscription request can be rejected (current status: {_request_status(row)})."
            )
        now = _utcnow()
        history = list(row.history or [])
        history.append(
            {
                "id": str(uuid.uuid4()),
                "date": now.date().isoformat(),
                "type": "rejection",
                "fromStatus": "pending",
                "toStatus": "rejected",
                "message": reason,
            }
        )
        row.status = "rejected"
        row.reviewed_by = actor.id
        row.reviewed_at = now
        row.rejection_reason = reason
        if payload.internalReviewNote is not None:
            row.internal_review_note = payload.internalReviewNote.strip() or None
        row.history = history
        _record_audit(
            db,
            action="subscription_request_rejected",
            actor=actor,
            company=row.company,
            subscription_id=row.id,
            details={
                "planId": str(SINGLE_SUBSCRIPTION_PLAN_ID),
                "fromStatus": "pending",
                "toStatus": "rejected",
                "rejectionReason": reason,
            },
        )
        db.commit()
        db.refresh(row)
        return _request_response(row)

    # ------------------- Super Admin subscription management -------------------
    @classmethod
    def update_subscription_dates(
        cls,
        db: Session,
        actor: User,
        subscription_id: uuid.UUID,
        payload: SubscriptionDatesUpdateInput,
    ) -> SubscriptionRequestResponse:
        if payload.endDate <= payload.startDate:
            raise BadRequestError(message="Subscription end date must be after the start date.")
        row = cls._load_for_review(db, subscription_id)
        if row.status == "superseded":
            raise ConflictError(message="A superseded subscription's dates cannot be changed.")
        if row.status == "revoked":
            raise ConflictError(
                message="A revoked subscription cannot be edited. The company must submit a new request."
            )
        if row.status == "pending":
            raise ConflictError(message="A pending request has no subscription dates to change yet.")
        if row.status == "rejected":
            raise ConflictError(message="A rejected request has no subscription dates to change.")
        prev_start, prev_end, prev_status = row.start_date, row.end_date, row.status
        new_status = "active" if payload.endDate >= _today() else "expired"
        row.start_date = payload.startDate
        row.end_date = payload.endDate
        row.status = new_status
        now = _utcnow()
        history = list(row.history or [])
        history.append({
            "id": str(uuid.uuid4()),
            "date": now.date().isoformat(),
            "type": "status_change",
            "fromStatus": prev_status,
            "toStatus": new_status,
            "message": (
                f"Subscription dates changed by Super Admin: "
                f"{prev_start.isoformat() if prev_start else '?'} to {payload.startDate.isoformat()} start, "
                f"{prev_end.isoformat() if prev_end else '?'} to {payload.endDate.isoformat()} end."
            ),
        })
        row.history = history
        _record_audit(
            db,
            action="subscription_dates_changed",
            actor=actor,
            company=row.company,
            subscription_id=row.id,
            details={
                "subscriptionId": str(row.id),
                "previousStartDate": prev_start.isoformat() if prev_start else None,
                "newStartDate": payload.startDate.isoformat(),
                "previousEndDate": prev_end.isoformat() if prev_end else None,
                "newEndDate": payload.endDate.isoformat(),
                "fromStatus": prev_status,
                "toStatus": new_status,
                "reason": (payload.reason.strip() if payload.reason and payload.reason.strip() else None),
            },
        )
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError(
                message="The company already has another active subscription; its dates must be changed or revoked first."
            ) from exc
        db.commit()
        db.refresh(row)
        return _request_response(row)

    @classmethod
    def revoke_subscription(
        cls,
        db: Session,
        actor: User,
        subscription_id: uuid.UUID,
        payload: SubscriptionRevokeInput,
    ) -> SubscriptionRequestResponse:
        row = cls._load_for_review(db, subscription_id)
        if row.status != "active":
            raise ConflictError(
                message=f"Only an active subscription can be revoked (current status: {_request_status(row)})."
            )
        now = _utcnow()
        reason = payload.reason.strip() if payload.reason and payload.reason.strip() else None
        prev_status = row.status
        row.status = "revoked"
        row.revoked_at = now
        row.revoked_by = actor.id
        row.revocation_reason = reason
        history = list(row.history or [])
        history.append({
            "id": str(uuid.uuid4()),
            "date": now.date().isoformat(),
            "type": "status_change",
            "fromStatus": prev_status,
            "toStatus": "revoked",
            "message": f"Subscription revoked by Super Admin." + (f" Reason: {reason}" if reason else ""),
        })
        row.history = history
        _record_audit(
            db,
            action="subscription_revoked",
            actor=actor,
            company=row.company,
            subscription_id=row.id,
            details={
                "subscriptionId": str(row.id),
                "fromStatus": prev_status,
                "toStatus": "revoked",
                "reason": reason,
            },
        )
        db.commit()
        db.refresh(row)
        return _request_response(row)
