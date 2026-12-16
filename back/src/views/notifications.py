"""Notification routes: catalog, endpoint test, delivery log and bell."""

import logging
from dataclasses import dataclass
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError

from controllers.activity.generation_schedule import read_zone
from controllers.notifications import inbox, web_push
from controllers.notifications.config import (
    ENDPOINT_KINDS,
    parse_endpoint,
)
from controllers.notifications.digest import build_digest
from controllers.notifications.dispatcher import (
    NotificationDispatcher,
    emit,
    make_event,
    record,
    send_one,
)
from controllers.notifications.events import BUILTIN_EVENTS, DAILY_DIGEST, TEST_EVENT
from controllers.notifications.routing import Message
from controllers.notifications.scheduler import utc_now
from controllers.notifications.senders import deliver
from db import get_db
from db.models import NotificationLog

router = APIRouter(prefix="/notifications", tags=["Notifications"])

logger = logging.getLogger(__name__)

DEFAULT_LOG_LIMIT = 100
MAX_LOG_LIMIT = 500
TEST_TITLE = "AthenaCognis test"
TEST_BODY = "Notifications reach this endpoint."
TEST_ROUTE = "Test"
DIGEST_UNROUTED = (
    "Notifications are off or no enabled route listens to “Morning digest”."
)


class EndpointDraft(BaseModel):
    """Endpoint typed in the settings, saved or not."""

    id: str = "draft"
    name: str
    kind: str
    options: dict[str, str] = Field(default_factory=dict)


@dataclass(frozen=True)
class TestResult:
    """Outcome of an endpoint test."""

    delivered: bool
    error: str


@dataclass(frozen=True)
class DigestSent:
    """Digest queued by the resend button."""

    summary: str
    # Why the smart (AI) digest fell back to the plain one, empty when it did not.
    ai_error: str = ""


@dataclass(frozen=True)
class LogEntry:
    """One delivery of the log."""

    id: int
    created: datetime
    event: str
    route: str
    endpoint: str
    title: str
    delivered: bool
    error: str


@dataclass(frozen=True)
class LogPage:
    """One page of the delivery log."""

    total: int
    items: list[LogEntry]


@router.get("/catalog")
def catalog() -> dict[str, object]:
    """
    List the events routes can listen to and the endpoint kinds

    Args:
        None
    Returns:
        dict[str, object]: events, endpoint kinds
    """
    builtin = [event for event in BUILTIN_EVENTS if event.key != TEST_EVENT]
    return {
        "events": [event.view() for event in builtin],
        "endpoint_kinds": [kind.view() for kind in ENDPOINT_KINDS],
    }


@router.post("/endpoints/test")
def test_endpoint(draft: EndpointDraft) -> TestResult:
    """
    Send a test message to an endpoint (works before it is saved)

    Args:
        draft (EndpointDraft): endpoint
    Returns:
        TestResult: delivered or the endpoint's error
    Raises:
        HTTPException: 400 when the endpoint misses a setting or has a bad URL
    """
    endpoint = parse_endpoint({**draft.dict(), "enabled": True})
    if endpoint is None:
        raise HTTPException(
            status_code=400,
            detail="Fill every required field (URLs start with http:// or https://).",
        )
    event = make_event(TEST_EVENT, {"message": TEST_BODY})
    message = Message(TEST_TITLE, TEST_BODY, "normal")
    delivery = send_one(endpoint, message, event, TEST_ROUTE, deliver)
    record([delivery])
    return TestResult(delivery.delivered, delivery.error)


@router.post("/digest/send", status_code=202)
def send_digest() -> DigestSent:
    """
    Send the morning digest of today now, through the routes listening to it

    Args:
        None
    Returns:
        DigestSent: digest text queued for delivery
    Raises:
        HTTPException: 409 when notifications are off or no enabled route listens to it
        HTTPException: 500 when the digest data cannot be read
    """
    read = NotificationDispatcher.read_setting
    if read is None or not NotificationDispatcher.is_active(DAILY_DIGEST):
        raise HTTPException(status_code=409, detail=DIGEST_UNROUTED)
    try:
        fields = build_digest(utc_now(), read_zone(read), read)
    except SQLAlchemyError as error:
        logger.exception("Morning digest unavailable")
        raise HTTPException(
            status_code=500, detail="Digest data unavailable"
        ) from error
    emit(DAILY_DIGEST, fields)
    return DigestSent(str(fields["summary"]), str(fields.get("ai_error", "")))


@router.get("/log")
def delivery_log(
    limit: int = Query(DEFAULT_LOG_LIMIT, ge=1, le=MAX_LOG_LIMIT),
    offset: int = Query(0, ge=0),
) -> LogPage:
    """
    List one page of deliveries, newest first, with the total count

    Args:
        limit (int): rows returned
        offset (int): rows skipped
    Returns:
        LogPage: total count and deliveries
    Raises:
        HTTPException: 500 when the database cannot be read
    """
    try:
        with get_db() as db:
            total = db.scalar(select(func.count()).select_from(NotificationLog))
            rows = db.scalars(
                select(NotificationLog)
                .order_by(NotificationLog.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
            return LogPage(total or 0, [_entry(row) for row in rows])
    except SQLAlchemyError as error:
        logger.exception("Notification log unavailable")
        raise HTTPException(
            status_code=500, detail="Notification log unavailable"
        ) from error


def _entry(row: NotificationLog) -> LogEntry:
    """
    Serialize a log row

    Args:
        row (NotificationLog): row
    Returns:
        LogEntry: entry
    """
    return LogEntry(
        row.id,
        row.created,
        row.event,
        row.route,
        row.endpoint,
        row.title,
        row.delivered,
        row.error,
    )


@router.delete("/log")
def clear_log() -> dict[str, str]:
    """
    Delete every delivery of the log

    Args:
        None
    Returns:
        dict[str, str]: confirmation
    Raises:
        HTTPException: 500 when the database cannot be written
    """
    try:
        with get_db() as db:
            db.execute(delete(NotificationLog))
            db.commit()
    except SQLAlchemyError as error:
        logger.exception("Could not clear the notification log")
        raise HTTPException(
            status_code=500, detail="Could not clear the log"
        ) from error
    return {"message": "Notification log cleared."}


class ReadRequest(BaseModel):
    """Bell messages to mark read; no ids = all."""

    ids: list[int] | None = None


@router.get("/inbox")
def bell_inbox(
    limit: int = Query(DEFAULT_LOG_LIMIT, ge=1, le=MAX_LOG_LIMIT),
    after_id: int = Query(0, ge=0),
) -> inbox.InboxPage:
    """
    List the in-app bell messages, newest first, with the unread count

    Args:
        limit (int): messages returned
        after_id (int): only messages newer than this id
    Returns:
        inbox.InboxPage: unread count and messages
    Raises:
        HTTPException: 500 when the database cannot be read
    """
    try:
        return inbox.page(limit, after_id)
    except SQLAlchemyError as error:
        logger.exception("Notification inbox unavailable")
        raise HTTPException(
            status_code=500, detail="Notification inbox unavailable"
        ) from error


@router.post("/inbox/read")
def mark_inbox_read(body: ReadRequest) -> dict[str, str]:
    """
    Mark bell messages read

    Args:
        body (ReadRequest): ids, none for all
    Returns:
        dict[str, str]: confirmation
    Raises:
        HTTPException: 500 when the database cannot be written
    """
    try:
        inbox.mark_read(body.ids)
    except SQLAlchemyError as error:
        logger.exception("Could not mark notifications read")
        raise HTTPException(
            status_code=500, detail="Could not mark notifications read"
        ) from error
    return {"message": "Notifications marked read."}


@router.delete("/inbox")
def clear_inbox() -> dict[str, str]:
    """
    Delete every bell message

    Args:
        None
    Returns:
        dict[str, str]: confirmation
    Raises:
        HTTPException: 500 when the database cannot be written
    """
    try:
        inbox.clear()
    except SQLAlchemyError as error:
        logger.exception("Could not clear the notification inbox")
        raise HTTPException(
            status_code=500, detail="Could not clear the inbox"
        ) from error
    return {"message": "Notification inbox cleared."}


class PushKeys(BaseModel):
    """Encryption keys of a push subscription."""

    p256dh: str
    auth: str


class PushSubscribeRequest(BaseModel):
    """Subscription returned by PushManager.subscribe."""

    endpoint: str
    keys: PushKeys
    user_agent: str = ""


class PushUnsubscribeRequest(BaseModel):
    """Subscription to forget."""

    endpoint: str


@router.get("/push/key")
def push_public_key() -> dict[str, str]:
    """
    Give the VAPID public key browsers subscribe with

    Args:
        None
    Returns:
        dict[str, str]: base64url public key
    Raises:
        HTTPException: 500 when the key cannot be read or stored
    """
    try:
        return {"public_key": web_push.public_key()}
    except SQLAlchemyError as error:
        logger.exception("Web Push key unavailable")
        raise HTTPException(status_code=500, detail="Push key unavailable") from error


@router.post("/push/subscribe")
def push_subscribe(body: PushSubscribeRequest) -> dict[str, str]:
    """
    Store the push subscription of this device

    Args:
        body (PushSubscribeRequest): subscription
    Returns:
        dict[str, str]: confirmation
    Raises:
        HTTPException: 400 when the subscription is invalid, 500 on a database error
    """
    subscription = web_push.Subscription(
        body.endpoint, body.keys.p256dh, body.keys.auth, body.user_agent
    )
    try:
        web_push.subscribe(subscription)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except SQLAlchemyError as error:
        logger.exception("Could not store a push subscription")
        raise HTTPException(
            status_code=500, detail="Could not store the subscription"
        ) from error
    return {"message": "Device subscribed."}


@router.post("/push/unsubscribe")
def push_unsubscribe(body: PushUnsubscribeRequest) -> dict[str, str]:
    """
    Forget the push subscription of this device

    Args:
        body (PushUnsubscribeRequest): subscription endpoint
    Returns:
        dict[str, str]: confirmation
    Raises:
        HTTPException: 500 on a database error
    """
    try:
        web_push.unsubscribe(body.endpoint)
    except SQLAlchemyError as error:
        logger.exception("Could not remove a push subscription")
        raise HTTPException(
            status_code=500, detail="Could not remove the subscription"
        ) from error
    return {"message": "Device unsubscribed."}
