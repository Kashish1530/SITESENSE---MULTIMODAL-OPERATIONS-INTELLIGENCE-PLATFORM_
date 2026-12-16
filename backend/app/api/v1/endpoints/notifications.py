from typing import Any, Dict, List
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.system import Notification
from app.models.users_sites import User

router = APIRouter()


def _serialize_notification(n: Notification) -> Dict[str, Any]:
    return {
        "id": str(n.id),
        "title": n.title,
        "message": n.message,
        "notification_type": n.notification_type,
        "status": n.status,
        "is_read": n.is_read,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


@router.get(
    "",
    response_model=Dict[str, Any],
    summary="List User Notifications",
    description="Returns notifications with title and message for the authenticated user.",
)
def list_notifications(
    limit: int = Query(25, ge=1, le=100),
    unread_only: bool = Query(False, description="When true, only return unread notifications."),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    query = db.query(Notification).filter(Notification.user_id == current_user.id)
    if unread_only:
        query = query.filter(Notification.status != "read")
    rows: List[Notification] = (
        query
        .order_by(Notification.created_at.desc())
        .limit(limit)
        .all()
    )
    unread_count = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id, Notification.status != "read")
        .count()
    )
    items = [_serialize_notification(n) for n in rows]
    return {"items": items, "total": len(items), "unread_count": unread_count}


@router.patch(
    "/{notification_id}/read",
    response_model=Dict[str, Any],
    summary="Mark Notification Read",
)
def mark_notification_read(
    notification_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    row = (
        db.query(Notification)
        .filter(Notification.id == notification_id, Notification.user_id == current_user.id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Notification not found.")
    row.status = "read"
    db.commit()
    db.refresh(row)
    return _serialize_notification(row)


@router.post(
    "/read-all",
    response_model=Dict[str, Any],
    summary="Mark All Notifications Read",
)
def mark_all_notifications_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    updated = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id, Notification.status != "read")
        .update({"status": "read"}, synchronize_session=False)
    )
    db.commit()
    return {"success": True, "marked_read": int(updated or 0)}
