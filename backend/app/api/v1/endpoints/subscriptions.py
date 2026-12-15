"""Company-side subscription endpoints (identity derived from the session)."""

from typing import List

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.users_sites import User
from app.schemas.subscriptions import (
    SubscriptionCurrentResponse,
    SubscriptionPlanResponse,
    SubscriptionRequestCreate,
    SubscriptionRequestResponse,
)
from app.services.subscription_service import SubscriptionService

router = APIRouter()


@router.get(
    "/plans",
    response_model=List[SubscriptionPlanResponse],
    summary="List Available Subscription Plans",
)
def list_plans(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[SubscriptionPlanResponse]:
    return SubscriptionService.list_plans(db, active_only=True)


@router.get(
    "/current",
    response_model=SubscriptionCurrentResponse,
    summary="Get Current Company Subscription",
)
def get_current_subscription(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SubscriptionCurrentResponse:
    return SubscriptionService.get_current(db, user)


@router.get(
    "/requests",
    response_model=List[SubscriptionRequestResponse],
    summary="List My Company Subscription Requests",
)
def list_my_requests(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[SubscriptionRequestResponse]:
    return SubscriptionService.list_my_requests(db, user)


@router.post(
    "/requests",
    response_model=SubscriptionRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a Subscription Request (Company Admin)",
)
def create_request(
    payload: SubscriptionRequestCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SubscriptionRequestResponse:
    return SubscriptionService.create_request(db, user, payload)
