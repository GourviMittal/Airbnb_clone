"""Persistent user notifications API (guest & host)."""

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import func, select, update

from ..deps import DB, CurrentUser
from ..models import Notification
from ..schemas import NotificationOut, UnreadCountOut

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationOut])
def list_notifications(
    db: DB,
    user: CurrentUser,
    unread_only: bool = Query(default=False),
):
    query = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        query = query.where(Notification.is_read.is_(False))
    return list(
        db.scalars(query.order_by(Notification.created_at.desc(), Notification.id.desc())).all()
    )


@router.get("/unread-count", response_model=UnreadCountOut)
def unread_count(db: DB, user: CurrentUser):
    count = (
        db.scalar(
            select(func.count(Notification.id)).where(
                Notification.user_id == user.id,
                Notification.is_read.is_(False),
            )
        )
        or 0
    )
    return UnreadCountOut(unread_count=count)


@router.patch("/read-all", response_model=UnreadCountOut)
def mark_all_read(db: DB, user: CurrentUser):
    db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.is_read.is_(False))
        .values(is_read=True)
    )
    db.commit()
    return UnreadCountOut(unread_count=0)


@router.patch("/{notification_id}/read", response_model=NotificationOut)
def mark_notification_read(db: DB, user: CurrentUser, notification_id: int):
    notification = db.get(Notification, notification_id)
    if notification is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    if notification.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot modify another user's notification")
    notification.is_read = True
    db.commit()
    db.refresh(notification)
    return notification


@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_notification(db: DB, user: CurrentUser, notification_id: int):
    notification = db.get(Notification, notification_id)
    if notification is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    if notification.user_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot delete another user's notification")
    db.delete(notification)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
