"""Background dispatcher: events in, routed messages out, every delivery logged."""

import logging
import queue
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from controllers.notifications.config import (
    ENABLED_KEY,
    ENDPOINTS_KEY,
    ROUTES_KEY,
    Endpoint,
    Route,
    parse_endpoints,
    parse_routes,
)
from controllers.notifications.events import Event
from controllers.notifications.routing import (
    Message,
    compose,
    listens_to,
    matching_routes,
)
from controllers.notifications.senders import DeliveryError, deliver
from db import get_db
from db.models import NotificationLog

MAX_LOG_ROWS = 500
# Fields stay whole (long digests); the bell stores TEXT (64 KB, 4-byte emoji worst case).
MAX_FIELD_CHARS = 12_000
MAX_LOG_TEXT_CHARS = 255
MAX_QUEUED_EVENTS = 1_000

SettingReader = Callable[[str], object]
Deliverer = Callable[[Endpoint, Message, Event], None]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Delivery:
    """Outcome of one message sent to one endpoint."""

    event: str
    route: str
    endpoint: str
    title: str
    error: str

    @property
    def delivered(self) -> bool:
        """
        Tell whether the endpoint accepted the message

        Args:
            None
        Returns:
            bool: True without error
        """
        return not self.error


def make_event(key: str, fields: Mapping[str, object] | None = None) -> Event:
    """
    Build an event, its fields turned into short texts

    Args:
        key (str): event kind
        fields (Mapping[str, object] | None): event values
    Returns:
        Event: event
    """
    texts = {
        name: ("" if value is None else str(value))[:MAX_FIELD_CHARS]
        for name, value in (fields or {}).items()
    }
    return Event(key, texts)


def send_one(
    endpoint: Endpoint, message: Message, event: Event, route_name: str, send: Deliverer
) -> Delivery:
    """
    Deliver one message and report how it went (a failure never raises)

    Args:
        endpoint (Endpoint): endpoint
        message (Message): text
        event (Event): event
        route_name (str): route that chose the endpoint
        send (Deliverer): delivery function
    Returns:
        Delivery: outcome
    """
    error = ""
    try:
        send(endpoint, message, event)
    except DeliveryError as failure:
        error = str(failure) or "Delivery failed."
    except (KeyError, ValueError, OSError) as failure:
        logger.exception("Notification to %s crashed", endpoint.name)
        error = f"Unexpected error: {failure}"
    return Delivery(event.key, route_name, endpoint.name, message.title, error)


def dispatch(
    event: Event,
    routes: Sequence[Route],
    endpoints: Sequence[Endpoint],
    send: Deliverer = deliver,
) -> list[Delivery]:
    """
    Send an event through every matching route to its enabled endpoints

    Args:
        event (Event): event
        routes (Sequence[Route]): configured routes
        endpoints (Sequence[Endpoint]): configured endpoints
        send (Deliverer): delivery function
    Returns:
        list[Delivery]: one outcome per message sent
    """
    by_id = {endpoint.id: endpoint for endpoint in endpoints if endpoint.enabled}
    deliveries: list[Delivery] = []
    for route in matching_routes(routes, event):
        message = compose(route, event)
        for endpoint_id in route.endpoints:
            endpoint = by_id.get(endpoint_id)
            if endpoint is not None:
                deliveries.append(send_one(endpoint, message, event, route.name, send))
    return deliveries


def record(deliveries: Sequence[Delivery]) -> None:
    """
    Store delivery outcomes, keeping the latest rows only

    Args:
        deliveries (Sequence[Delivery]): outcomes
    """
    if not deliveries:
        return
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        with get_db() as db:
            db.add_all(_log_row(delivery, now) for delivery in deliveries)
            db.flush()
            _prune(db)
            db.commit()
    except SQLAlchemyError:
        logger.exception("Could not store %d notification log rows", len(deliveries))


def _log_row(delivery: Delivery, now: datetime) -> NotificationLog:
    """
    Build the log row of a delivery

    Args:
        delivery (Delivery): outcome
        now (datetime): naive UTC moment
    Returns:
        NotificationLog: row
    """
    return NotificationLog(
        created=now,
        event=delivery.event[:MAX_LOG_TEXT_CHARS],
        route=delivery.route[:MAX_LOG_TEXT_CHARS],
        endpoint=delivery.endpoint[:MAX_LOG_TEXT_CHARS],
        title=delivery.title[:MAX_LOG_TEXT_CHARS],
        delivered=delivery.delivered,
        error=delivery.error,
    )


def _prune(db: Session) -> None:
    """
    Delete log rows older than the latest MAX_LOG_ROWS

    Args:
        db (Session): open session
    """
    cutoff = db.scalar(
        select(NotificationLog.id)
        .order_by(NotificationLog.id.desc())
        .offset(MAX_LOG_ROWS)
        .limit(1)
    )
    if cutoff is not None:
        db.execute(delete(NotificationLog).where(NotificationLog.id <= cutoff))


class NotificationDispatcher:
    """Daemon thread draining the event queue."""

    events: "queue.Queue[Event]" = queue.Queue(maxsize=MAX_QUEUED_EVENTS)
    thread: threading.Thread | None = None
    read_setting: SettingReader | None = None

    @classmethod
    def start(cls, read_setting: SettingReader) -> None:
        """
        Start the dispatcher thread once

        Args:
            read_setting (SettingReader): reader of a setting by key
        """
        cls.read_setting = read_setting
        if cls.thread is not None and cls.thread.is_alive():
            return
        cls.thread = threading.Thread(target=cls.run, name="notifications", daemon=True)
        cls.thread.start()

    @classmethod
    def is_enabled(cls) -> bool:
        """
        Tell whether events are dispatched (started and switched on in the settings)

        Args:
            None
        Returns:
            bool: True when on
        """
        return cls.read_setting is not None and cls.read_setting(ENABLED_KEY) is True

    @classmethod
    def is_active(cls, key: str) -> bool:
        """
        Tell whether an event is dispatched: notifications on and an enabled route hears it

        Args:
            key (str): event kind
        Returns:
            bool: True when the event would be routed
        """
        if cls.read_setting is None:
            return False
        try:
            if not cls.is_enabled():
                return False
            routes = parse_routes(cls.read_setting(ROUTES_KEY))
            return any(route.enabled and listens_to(route, key) for route in routes)
        except HTTPException:
            # get_setting raises it when the database fails: emitting must never raise.
            logger.warning("Notification settings unreadable, %s dropped.", key)
            return False

    @classmethod
    def emit(cls, key: str, fields: Mapping[str, object] | None = None) -> None:
        """
        Queue an event; dropped when no enabled route hears it or the dispatcher is stopped

        Args:
            key (str): event kind
            fields (Mapping[str, object] | None): event values
        """
        if not cls.is_active(key):
            return
        try:
            cls.events.put_nowait(make_event(key, fields))
        except queue.Full:
            logger.warning("Notification queue full, %s dropped.", key)

    @classmethod
    def run(cls) -> None:
        """
        Handle events forever; one failing event never stops the thread
        """
        while True:
            event = cls.events.get()
            try:
                record(cls.handle(event))
            except (SQLAlchemyError, OSError, ValueError, HTTPException):
                logger.exception("Notification dispatch crashed on %s", event.key)

    @classmethod
    def handle(cls, event: Event) -> list[Delivery]:
        """
        Dispatch one event with the current settings

        Args:
            event (Event): event
        Returns:
            list[Delivery]: outcomes
        """
        routes, endpoints = cls.current_config()
        return dispatch(event, routes, endpoints)

    @classmethod
    def current_config(cls) -> tuple[list[Route], list[Endpoint]]:
        """
        Read routes and endpoints from the settings

        Args:
            None
        Returns:
            tuple[list[Route], list[Endpoint]]: routes, endpoints
        """
        read = cls.read_setting
        if read is None:
            return [], []
        return parse_routes(read(ROUTES_KEY)), parse_endpoints(read(ENDPOINTS_KEY))


def emit(key: str, fields: Mapping[str, object] | None = None) -> None:
    """
    Report an event to the notification system (never raises, never blocks)

    Args:
        key (str): event kind
        fields (Mapping[str, object] | None): event values
    """
    NotificationDispatcher.emit(key, fields)
