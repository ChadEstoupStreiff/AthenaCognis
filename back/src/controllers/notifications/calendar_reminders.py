"""Report agenda events starting soon as `calendar.event_soon`."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from controllers.activity.agenda_ics import CalendarEvent
from controllers.activity.base import SourceUnavailableError, TimeRange
from controllers.notifications import events as ev

if TYPE_CHECKING:
    from controllers.activity.agenda_source import AgendaDataSource

START_FORMAT = "%H:%M"
SECONDS_PER_MINUTE = 60
# Agenda states where the user linked calendars (mirrors ActivityGenerationManager).
LINKED_STATES = ("active", "disabled")

Emitter = Callable[[str, dict[str, object]], None]
EventReader = Callable[[TimeRange], list[CalendarEvent]]

logger = logging.getLogger(__name__)


def linked_agenda() -> "AgendaDataSource | None":
    """
    Agenda source when the user linked calendars, else None

    Args:
        None
    Returns:
        AgendaDataSource | None: agenda source
    """
    from controllers.activity.agenda_source import AGENDA_DESCRIPTOR, AgendaDataSource
    from controllers.activity.registry import get_source

    source = get_source(AGENDA_DESCRIPTOR.key)
    if not isinstance(source, AgendaDataSource) or source.state() not in LINKED_STATES:
        return None
    return source


def agenda_reader() -> EventReader | None:
    """
    Reader of the linked agenda, None when no calendar is linked

    Args:
        None
    Returns:
        EventReader | None: timed event reader
    """
    source = linked_agenda()
    return None if source is None else source.timed_events


class CalendarReminders:
    """Remembers the occurrences already announced (one reminder each)."""

    def __init__(self) -> None:
        """
        Start with nothing announced
        """
        self.announced: set[tuple[str, datetime]] = set()

    def check(
        self,
        now: datetime,
        lead: timedelta,
        zone: ZoneInfo,
        read: EventReader,
        send: Emitter,
    ) -> int:
        """
        Emit one reminder per event starting within the lead time

        Args:
            now (datetime): naive UTC now
            lead (timedelta): reminder time before the start (0 = off)
            zone (ZoneInfo): user zone, for the start time shown
            read (EventReader): agenda reader
            send (Emitter): event emitter
        Returns:
            int: reminders emitted
        """
        if lead <= timedelta(0):
            return 0
        try:
            events = read(TimeRange(now, now + lead))
        except SourceUnavailableError as error:
            logger.warning("Agenda unreadable for reminders: %s", error)
            return 0
        fresh = [
            e
            for e in events
            if e.start > now and (e.uid, e.start) not in self.announced
        ]
        for event in fresh:
            self.announced.add((event.uid, event.start))
            send(ev.CALENDAR_EVENT_SOON, _fields_of(event, now, zone))
        self.announced = {item for item in self.announced if item[1] > now}
        return len(fresh)


def _fields_of(
    event: CalendarEvent, now: datetime, zone: ZoneInfo
) -> dict[str, object]:
    """
    Event fields of an agenda occurrence

    Args:
        event (CalendarEvent): occurrence (naive UTC start)
        now (datetime): naive UTC now
        zone (ZoneInfo): user zone
    Returns:
        dict[str, object]: title, start, minutes, location, calendar
    """
    local_start = event.start.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone)
    minutes = max(1, round((event.start - now).total_seconds() / SECONDS_PER_MINUTE))
    return {
        "title": event.title,
        "start": local_start.strftime(START_FORMAT),
        "minutes": minutes,
        "location": event.location,
        "calendar": event.calendar,
    }
