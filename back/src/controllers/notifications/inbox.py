"""In-app bell: messages stored in the database, read by the front."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from db import get_db
from db.models import AppNotification

MAX_INBOX_ROWS = 300
MAX_TITLE_CHARS = 255


@dataclass(frozen=True)
class InboxItem:
    """One bell message as the front reads it."""

    id: int
    created: datetime
    event: str
    title: str
    body: str
    priority: str
    is_read: bool


@dataclass(frozen=True)
class InboxPage:
    """Latest bell messages and the unread count."""

    unread: int
    items: list[InboxItem]


def store(event: str, title: str, body: str, priority: str) -> None:
    """
    Add a message to the bell, keeping the latest MAX_INBOX_ROWS

    Args:
        event (str): event key
        title (str): title
        body (str): body
        priority (str): low, normal or high
    """
    with get_db() as db:
        db.add(
            AppNotification(
                created=datetime.now(UTC).replace(tzinfo=None),
                event=event,
                title=title[:MAX_TITLE_CHARS],
                body=body,
                priority=priority,
                is_read=False,
            )
        )
        db.flush()
        _prune(db)
        db.commit()


def _prune(db: Session) -> None:
    """
    Delete messages older than the latest MAX_INBOX_ROWS

    Args:
        db (Session): open session
    """
    cutoff = db.scalar(
        select(AppNotification.id)
        .order_by(AppNotification.id.desc())
        .offset(MAX_INBOX_ROWS)
        .limit(1)
    )
    if cutoff is not None:
        db.execute(delete(AppNotification).where(AppNotification.id <= cutoff))


def _item(row: AppNotification) -> InboxItem:
    """
    Serialize a row

    Args:
        row (AppNotification): row
    Returns:
        InboxItem: item
    """
    return InboxItem(
        row.id, row.created, row.event, row.title, row.body, row.priority, row.is_read
    )


def page(limit: int, after_id: int = 0) -> InboxPage:
    """
    Latest messages, newest first

    Args:
        limit (int): messages returned
        after_id (int): only messages newer than this id (0 = all)
    Returns:
        InboxPage: unread count and messages
    """
    with get_db() as db:
        rows = db.scalars(
            select(AppNotification)
            .where(AppNotification.id > after_id)
            .order_by(AppNotification.id.desc())
            .limit(limit)
        ).all()
        unread = db.scalar(
            select(func.count(AppNotification.id)).where(
                AppNotification.is_read.is_(False)
            )
        )
        return InboxPage(int(unread or 0), [_item(row) for row in rows])


def mark_read(ids: Sequence[int] | None) -> None:
    """
    Mark messages read

    Args:
        ids (Sequence[int] | None): messages, None for all
    """
    statement = update(AppNotification).values(is_read=True)
    if ids is not None:
        statement = statement.where(AppNotification.id.in_(ids))
    with get_db() as db:
        db.execute(statement)
        db.commit()


def clear() -> None:
    """
    Delete every bell message
    """
    with get_db() as db:
        db.execute(delete(AppNotification))
        db.commit()
