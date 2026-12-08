"""In-process fan-out of mail changes to the open browser streams (Server-Sent Events)."""

import asyncio
import json
import logging
import threading
from collections.abc import AsyncGenerator
from dataclasses import asdict, dataclass
from typing import Literal

# Events kept per stream while the browser reads slowly; older ones are dropped beyond it.
MAX_PENDING_EVENTS = 100
# Silence longer than this sends a comment line: keeps proxies from closing the stream.
HEARTBEAT_SECONDS = 25.0
# Delay the browser waits before reconnecting a dropped stream.
RETRY_MILLISECONDS = 5_000
MAIL_EVENT = "mail"
HEARTBEAT_LINE = ": ping\n\n"

MailChange = Literal["synced", "routed"]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MailEvent:
    """Stored mail changed: views should re-read it."""

    reason: MailChange
    account_id: str
    count: int

    def to_sse(self) -> str:
        """
        Format the event as one Server-Sent Events message

        Returns:
            str: `event:` and `data:` lines followed by the blank separator line
        """
        return f"event: {MAIL_EVENT}\ndata: {json.dumps(asdict(self))}\n\n"


class Subscription:
    """Queue of one open stream, filled from any thread."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        """
        Bind the queue to the event loop serving the stream

        Args:
            loop (asyncio.AbstractEventLoop): loop reading the queue
        """
        self.loop = loop
        self.queue: asyncio.Queue[MailEvent] = asyncio.Queue(MAX_PENDING_EVENTS)

    def push(self, event: MailEvent) -> None:
        """
        Hand an event to the stream's loop (safe from worker threads)

        Args:
            event (MailEvent): event
        """
        self.loop.call_soon_threadsafe(self._put, event)

    def _put(self, event: MailEvent) -> None:
        """
        Queue an event, dropping it when the stream is too far behind

        Args:
            event (MailEvent): event
        """
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning("Mail stream full, dropping %s", event)


_SUBSCRIPTIONS: set[Subscription] = set()
_LOCK = threading.Lock()


def subscribe() -> Subscription:
    """
    Open a stream queue (call from the event loop that will read it)

    Returns:
        Subscription: queue receiving every event published from now on
    """
    subscription = Subscription(asyncio.get_running_loop())
    with _LOCK:
        _SUBSCRIPTIONS.add(subscription)
    return subscription


def unsubscribe(subscription: Subscription) -> None:
    """
    Close a stream queue

    Args:
        subscription (Subscription): queue from subscribe()
    """
    with _LOCK:
        _SUBSCRIPTIONS.discard(subscription)


def publish(event: MailEvent) -> None:
    """
    Send an event to every open stream

    Args:
        event (MailEvent): event
    """
    with _LOCK:
        subscriptions = list(_SUBSCRIPTIONS)
    for subscription in subscriptions:
        try:
            subscription.push(event)
        except RuntimeError as error:  # loop closed: the stream is gone
            logger.debug("Mail stream closed: %s", error)
            unsubscribe(subscription)


async def event_stream(
    subscription: Subscription, heartbeat_seconds: float = HEARTBEAT_SECONDS
) -> AsyncGenerator[str, None]:
    """
    Yield the Server-Sent Events text of a stream until it is closed

    Args:
        subscription (Subscription): queue of the stream
        heartbeat_seconds (float): longest silence before a heartbeat comment
    Returns:
        AsyncGenerator[str, None]: retry delay, then events and heartbeats
    """
    try:
        yield f"retry: {RETRY_MILLISECONDS}\n\n"
        while True:
            try:
                event = await asyncio.wait_for(subscription.queue.get(), heartbeat_seconds)
            except TimeoutError:
                yield HEARTBEAT_LINE
                continue
            yield event.to_sse()
    finally:
        unsubscribe(subscription)
