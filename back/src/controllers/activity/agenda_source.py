"""Agenda data source: events of Google, iCloud and other ICS calendar links."""

import time
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from controllers.activity.agenda_ics import (
    CalendarError,
    CalendarEvent,
    FetchIcs,
    calendar_events,
    http_ics,
    parse_link,
)
from controllers.activity.base import (
    PEOPLE_CONTENT,
    SUMMARY_CONTENT,
    Activity,
    ContentField,
    DataSource,
    SourceDescriptor,
    SourceUnavailableError,
    TimeRange,
)
from controllers.activity.common import excerpt
from controllers.activity.config import (
    ConfigField,
    JsonDict,
    SettingReader,
    SourceConfig,
)

AGENDA_DESCRIPTOR = SourceDescriptor(
    "agenda",
    "Agenda",
    "pi pi-calendar",
    "Events from Google, iCloud or any ICS calendar link.",
)
FETCH_TIMEOUT_SECONDS = 15.0
CACHE_TTL_SECONDS = 300.0
SECONDS_PER_MINUTE = 60
MINUTES_PER_HOUR = 60
EVENT_KIND = "event"
ALL_DAY_KIND = "all_day"
TENTATIVE = "TENTATIVE"
ONE_DAY = timedelta(days=1)

AGENDA_CONTENT = [
    ContentField(SUMMARY_CONTENT, "Event description"),
    ContentField(PEOPLE_CONTENT, "Attendees"),
    ContentField("duration", "Duration"),
    ContentField("provider", "Provider", default=False),
    ContentField("calendar", "Calendar"),
    ContentField("status", "Status"),
    ContentField("location", "Location"),
]


CALENDARS_FIELD = "calendars"
SKIP_ALL_DAY = "skip_all_day"
SHARE_PEOPLE = "share_people"
# Settings of the single-list layout, read once as the default calendar list.
LEGACY_LINK_FIELDS = ("google", "icloud", "custom")
CUSTOM_PROVIDER = "custom"
# Connector named in activity ids and details, found from the link host.
PROVIDER_HOSTS: tuple[tuple[str, str], ...] = (
    ("google", "google.com"),
    ("icloud", "icloud.com"),
)
CALENDARS_HINT = (
    "One entry per agenda, each with its own name and privacy. Google: Calendar "
    "settings → Integrate calendar → Secret address in iCal format. iCloud: share "
    "the calendar → Public calendar → copy the webcal:// link. Others (e.g. "
    "Nextcloud): any ICS or webcal URL; login as https://user:password@host/…."
)


@dataclass(frozen=True)
class Calendar:
    """One linked agenda: name, ICS link and its own privacy settings."""

    name: str
    link: str
    skip_all_day: bool = False
    share_people: bool = True

    @property
    def provider(self) -> str:
        """
        Connector of the link, from its host

        Returns:
            str: "google", "icloud" or "custom"
        """
        try:
            host = parse_link(self.link).host.lower()
        except CalendarError:
            return CUSTOM_PROVIDER
        for provider, suffix in PROVIDER_HOSTS:
            if host == suffix or host.endswith(f".{suffix}"):
                return provider
        return CUSTOM_PROVIDER

    @property
    def host(self) -> str:
        """
        Host of the link for messages (the path of a secret link stays hidden)

        Returns:
            str: host, "invalid link" when unparseable
        """
        try:
            return parse_link(self.link).host
        except CalendarError:
            return "invalid link"

    @property
    def label(self) -> str:
        """
        Name shown in messages

        Returns:
            str: name, the host when unnamed
        """
        return self.name or self.host


def parse_calendar(item: JsonDict) -> Calendar | None:
    """
    Read one stored calendar entry

    Args:
        item (JsonDict): stored entry
    Returns:
        Calendar | None: calendar, None without a link
    """
    link = item.get("link")
    if not isinstance(link, str) or not link.strip():
        return None
    name = item.get("name")
    skip_all_day = item.get(SKIP_ALL_DAY)
    share_people = item.get(SHARE_PEOPLE)
    return Calendar(
        name.strip() if isinstance(name, str) else "",
        link.strip(),
        skip_all_day is True,
        share_people is not False,
    )


def legacy_calendars(read: SettingReader, prefix: str) -> tuple[JsonDict, ...]:
    """
    Convert the links and toggles of the single-list layout into calendar entries

    Args:
        read (SettingReader): setting getter
        prefix (str): setting prefix of the source
    Returns:
        tuple[JsonDict, ...]: entries, unnamed, with the former shared toggles
    """
    skip_all_day = read(f"{prefix}{SKIP_ALL_DAY}") is True
    share_people = read(f"{prefix}{SHARE_PEOPLE}") is not False
    links: list[str] = []
    for name in LEGACY_LINK_FIELDS:
        raw = read(f"{prefix}{name}")
        text = raw if isinstance(raw, str) else ""
        links += [line.strip() for line in text.splitlines() if line.strip()]
    return tuple(
        {"name": "", "link": link, SKIP_ALL_DAY: skip_all_day, SHARE_PEOPLE: share_people}
        for link in links
    )


def duration_text(duration: timedelta, is_all_day: bool) -> str:
    """
    Format an event duration

    Args:
        duration (timedelta): duration
        is_all_day (bool): all-day event (counted in days)
    Returns:
        str: "N day(s)", "H h M min", "H h" or "M min"
    """
    if is_all_day:
        days = max(1, duration.days)
        return f"{days} day{'s' if days != 1 else ''}"
    hours, minutes = divmod(
        int(duration.total_seconds()) // SECONDS_PER_MINUTE, MINUTES_PER_HOUR
    )
    if hours and minutes:
        return f"{hours} h {minutes} min"
    return f"{hours} h" if hours else f"{minutes} min"


def event_details(event: CalendarEvent, calendar: Calendar) -> dict[str, str]:
    """
    Facts of an event useful to a day summary

    Args:
        event (CalendarEvent): event
        calendar (Calendar): agenda of the event (connector, location privacy)
    Returns:
        dict[str, str]: details
    """
    details = {
        "duration": duration_text(event.duration, event.is_all_day),
        "provider": calendar.provider,
    }
    if event.calendar:
        details["calendar"] = event.calendar
    if event.status == TENTATIVE:
        details["status"] = "tentative"
    if calendar.share_people and event.location:
        details["location"] = event.location
    return details


def covers_day(event: CalendarEvent, day: date) -> bool:
    """
    Tell whether an all-day event spans a day

    Args:
        event (CalendarEvent): occurrence
        day (date): day
    Returns:
        bool: True for an all-day event whose days include the day
    """
    if not event.is_all_day:
        return False
    last = event.start.date() + max(event.duration - ONE_DAY, timedelta())
    return event.start.date() <= day <= last


def event_activity(event: CalendarEvent, calendar: Calendar) -> Activity:
    """
    Build the activity of one event occurrence

    Args:
        event (CalendarEvent): occurrence
        calendar (Calendar): agenda of the event (attendees, location, notes privacy)
    Returns:
        Activity: normalized activity
    """
    share_people = calendar.share_people
    return Activity(
        id=f"agenda:{calendar.provider}:{event.uid}:{event.start:%Y%m%dT%H%M}",
        source=AGENDA_DESCRIPTOR.key,
        kind=ALL_DAY_KIND if event.is_all_day else EVENT_KIND,
        occurred_at=event.start,
        title=event.title,
        summary=excerpt(event.description) if share_people else "",
        actors=event.attendees if share_people else (),
        details=event_details(event, calendar),
    )


class AgendaDataSource(DataSource):
    """Calendar events read from ICS links, cached a few minutes per link."""

    descriptor = AGENDA_DESCRIPTOR
    fetch: FetchIcs = staticmethod(http_ics)

    def __init__(self) -> None:
        """
        Start with an empty download cache

        Returns:
            None
        """
        self._cache: dict[str, tuple[float, bytes]] = {}

    def calendars(self, config: SourceConfig) -> list[Calendar]:
        """
        Every linked agenda

        Args:
            config (SourceConfig): agenda settings
        Returns:
            list[Calendar]: calendars with a link, in entry order
        """
        parsed = (parse_calendar(item) for item in config.records(CALENDARS_FIELD))
        return [calendar for calendar in parsed if calendar is not None]

    def is_configured(self) -> bool:
        """
        Links are entered on the Activity page itself

        Returns:
            bool: always True
        """
        return True

    def detail(self) -> str:
        """
        Count the linked calendars

        Returns:
            str: "N calendar(s)" or "No calendar linked"
        """
        count = len(self.calendars(self.config()))
        if count == 0:
            return "No calendar linked"
        return f"{count} calendar{'s' if count != 1 else ''}"

    def content_fields(self) -> list[ContentField]:
        """
        Content a calendar event activity can carry

        Returns:
            list[ContentField]: content fields
        """
        return AGENDA_CONTENT

    def config_fields(self) -> list[ConfigField]:
        """
        Declare the calendar list, defaulting to the links of the single-list layout

        Returns:
            list[ConfigField]: fields
        """
        return [
            ConfigField(
                CALENDARS_FIELD,
                "Calendars",
                CALENDARS_HINT,
                "calendars",
                legacy_calendars(self.read_setting, self.setting_prefix),
                secret=True,
            ),
        ]

    def download(self, link: str) -> bytes:
        """
        Download a calendar, reusing a copy younger than CACHE_TTL_SECONDS

        Args:
            link (str): ICS link
        Returns:
            bytes: ICS content
        Raises:
            CalendarError: download failed
        """
        now = time.monotonic()
        cached = self._cache.get(link)
        if cached is not None and now - cached[0] < CACHE_TTL_SECONDS:
            return cached[1]
        data = self.fetch(link, FETCH_TIMEOUT_SECONDS)
        self._cache[link] = (now, data)
        return data

    def events_of(self, calendar: Calendar, window: TimeRange) -> list[CalendarEvent]:
        """
        Occurrences of one agenda in the window, labelled with the agenda name

        Args:
            calendar (Calendar): agenda
            window (TimeRange): time window
        Returns:
            list[CalendarEvent]: occurrences; calendar = entry name, else the ICS name
        Raises:
            CalendarError: download or parsing failed
        """
        events = calendar_events(self.download(calendar.link), window)
        if not calendar.name:
            return events
        return [replace(event, calendar=calendar.name) for event in events]

    def read_events(self, calendar: Calendar, window: TimeRange) -> list[CalendarEvent]:
        """
        Occurrences of one agenda in the window, failures named by agenda and host

        Args:
            calendar (Calendar): agenda
            window (TimeRange): time window
        Returns:
            list[CalendarEvent]: occurrences
        Raises:
            SourceUnavailableError: the calendar could not be read (message names its host)
        """
        try:
            return self.events_of(calendar, window)
        except CalendarError as error:
            raise SourceUnavailableError(
                f"{calendar.label} ({calendar.host}): {error}"
            ) from error

    def collect(self, window: TimeRange) -> list[Activity]:
        """
        Read the events of every linked calendar in the window

        Args:
            window (TimeRange): time window
        Returns:
            list[Activity]: one activity per occurrence
        Raises:
            SourceUnavailableError: a calendar could not be read (message names its host)
        """
        activities: list[Activity] = []
        for calendar in self.track(
            self.calendars(self.config()), "Reading calendars", "calendars"
        ):
            activities += [
                event_activity(event, calendar)
                for event in self.read_events(calendar, window)
                if not (calendar.skip_all_day and event.is_all_day)
            ]
        return activities

    def timed_events(self, window: TimeRange) -> list[CalendarEvent]:
        """
        Events with a start time (no all-day ones) of every linked calendar in the window

        Args:
            window (TimeRange): time window
        Returns:
            list[CalendarEvent]: occurrences, sorted by start
        Raises:
            SourceUnavailableError: a calendar could not be read (message names its host)
        """
        found = [
            event
            for calendar in self.calendars(self.config())
            for event in self.read_events(calendar, window)
            if not event.is_all_day
        ]
        return sorted(found, key=lambda event: event.start)

    def all_day_titles(self, day: date) -> tuple[str, ...]:
        """
        Titles of the all-day events spanning a day, in every linked calendar

        Args:
            day (date): day
        Returns:
            tuple[str, ...]: titles
        Raises:
            SourceUnavailableError: a calendar could not be read (message names its host)
        """
        midnight = datetime(day.year, day.month, day.day)
        window = TimeRange(midnight - ONE_DAY, midnight + 2 * ONE_DAY)
        return tuple(
            event.title
            for calendar in self.calendars(self.config())
            for event in self.read_events(calendar, window)
            if covers_day(event, day)
        )
