"""Time tools: hours summaries, agenda events (linked ICS calendars) and free slots."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from controllers.activity.agenda_ics import (
    CalendarError,
    CalendarEvent,
    calendar_events,
)
from controllers.activity.agenda_source import AgendaDataSource
from controllers.activity.base import TimeRange
from controllers.activity.generation_schedule import read_zone
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam
from views.calendar import search_calendar_records
from views.settings import get_setting

GROUPINGS = ("project", "week", "day")
NO_PROJECT = "(no project)"
HOURS_DECIMALS = 2
MAX_AGENDA_DAYS = 31
DEFAULT_AGENDA_DAYS = 7
DEFAULT_SLOT_MINUTES = 60
DEFAULT_DAY_START = "09:00"
DEFAULT_DAY_END = "18:00"
MAX_SLOTS = 30
SATURDAY = 5
CLOCK_FORMAT = "%H:%M"
AGENDA = AgendaDataSource()

JsonRow = dict[str, object]


@dataclass(frozen=True)
class LocalEvent:
    """Agenda event in the user's time zone."""

    title: str
    start: datetime
    end: datetime
    is_all_day: bool
    calendar: str
    location: str


def parse_day(value: str, name: str) -> date:
    """
    Parse a YYYY-MM-DD argument

    Args:
        value (str): text
        name (str): argument name, for the error
    Returns:
        date: day
    Raises:
        ToolError: when malformed
    """
    try:
        return date.fromisoformat(value[:10])
    except ValueError as error:
        raise ToolError(f"Argument '{name}' must be a date like 2026-01-31.") from error


def parse_clock(value: str, name: str) -> time:
    """
    Parse an HH:MM argument

    Args:
        value (str): text
        name (str): argument name, for the error
    Returns:
        time: clock time
    Raises:
        ToolError: when malformed
    """
    try:
        return datetime.strptime(value, CLOCK_FORMAT).time()
    except ValueError as error:
        raise ToolError(f"Argument '{name}' must be a time like 09:30.") from error


def day_range(args: ToolArgs, default_days: int) -> tuple[date, date]:
    """
    Read start_date / end_date (end included), defaulting to a span from today

    Args:
        args (ToolArgs): start_date, end_date
        default_days (int): span when end_date is absent
    Returns:
        tuple[date, date]: first and last day
    Raises:
        ToolError: when reversed or longer than MAX_AGENDA_DAYS
    """
    start_text = args.text("start_date")
    first = parse_day(start_text, "start_date") if start_text else date.today()
    end_text = args.text("end_date")
    last = parse_day(end_text, "end_date") if end_text else first + timedelta(days=default_days - 1)
    if last < first:
        raise ToolError("end_date is before start_date.")
    if (last - first).days >= MAX_AGENDA_DAYS:
        raise ToolError(f"Ask for at most {MAX_AGENDA_DAYS} days at once.")
    return first, last


def group_key(row: JsonRow, grouping: str) -> str:
    """
    Group label of one time entry

    Args:
        row (JsonRow): time entry (date, projects)
        grouping (str): "project", "week" or "day"
    Returns:
        str: label
    """
    day = row["date"] if isinstance(row["date"], datetime) else datetime.fromisoformat(str(row["date"]))
    if grouping == "day":
        return day.date().isoformat()
    if grouping == "week":
        year, week, _weekday = day.isocalendar()
        return f"{year}-W{week:02d}"
    projects = row.get("projects") or []
    return str(projects[0]) if isinstance(projects, list) and projects else NO_PROJECT


def summarize_hours(rows: Iterable[JsonRow], grouping: str) -> JsonRow:
    """
    Add up the hours of time entries per group

    Args:
        rows (Iterable[JsonRow]): time entries
        grouping (str): "project", "week" or "day"
    Returns:
        JsonRow: total and hours per group (largest first for projects, in order otherwise)
    """
    totals: dict[str, float] = defaultdict(float)
    for row in rows:
        totals[group_key(row, grouping)] += float(row["time_spent"])  # type: ignore[arg-type]
    by_hours = grouping == "project"
    ordered = sorted(totals.items(), key=lambda item: -item[1]) if by_hours else sorted(totals.items())
    return {
        "total_hours": round(sum(totals.values()), HOURS_DECIMALS),
        "by_" + grouping: {label: round(hours, HOURS_DECIMALS) for label, hours in ordered},
    }


def time_summary(args: ToolArgs) -> JsonRow:
    """
    Sum logged hours over a period, per project, week or day

    Args:
        args (ToolArgs): start_date, end_date, group_by, project
    Returns:
        JsonRow: period, total and hours per group
    Raises:
        ToolError: when group_by is unknown
    """
    grouping = (args.text("group_by", "project") or "project").lower()
    if grouping not in GROUPINGS:
        raise ToolError(f"group_by must be one of: {', '.join(GROUPINGS)}.")
    first = parse_day(args.required_text("start_date"), "start_date")
    last = parse_day(args.required_text("end_date"), "end_date")
    rows = search_calendar_records(None, first.isoformat(), last.isoformat(), args.text("project"))
    return {"from": first.isoformat(), "to": last.isoformat(), **summarize_hours(rows, grouping)}


def to_local(event: CalendarEvent, zone: ZoneInfo) -> LocalEvent:
    """
    Convert an agenda event (naive UTC) to the user's zone

    Args:
        event (CalendarEvent): event
        zone (ZoneInfo): user zone
    Returns:
        LocalEvent: event with local times (all-day events keep their dates)
    """
    if event.is_all_day:
        start = event.start
    else:
        start = event.start.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone).replace(tzinfo=None)
    return LocalEvent(event.title, start, start + event.duration, event.is_all_day, event.calendar, event.location)


def agenda_events(first: date, last: date) -> list[LocalEvent]:
    """
    Every event of the linked calendars between two days (included), local times

    Args:
        first (date): first day
        last (date): last day
    Returns:
        list[LocalEvent]: events by start
    Raises:
        ToolError: when no calendar is linked or one cannot be read
    """
    links = AGENDA.links(AGENDA.config())
    if not links:
        raise ToolError("No calendar is linked. Link one in Activity → Agenda.")
    zone = read_zone(get_setting)
    start = datetime.combine(first, time.min, zone).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    end = datetime.combine(last + timedelta(days=1), time.min, zone).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    window = TimeRange(start, end)
    found: list[LocalEvent] = []
    for provider, link in links:
        try:
            found += [to_local(event, zone) for event in calendar_events(AGENDA.download(link), window)]
        except CalendarError as error:
            raise ToolError(f"Cannot read the {provider.label} calendar: {error}") from error
    return sorted(found, key=lambda event: event.start)


def event_row(event: LocalEvent) -> JsonRow:
    """
    Describe an event for the model

    Args:
        event (LocalEvent): event
    Returns:
        JsonRow: title, day, times, calendar, location
    """
    row: JsonRow = {"title": event.title, "day": event.start.date().isoformat(), "calendar": event.calendar}
    if event.is_all_day:
        row["all_day"] = True
    else:
        row["start"] = event.start.strftime(CLOCK_FORMAT)
        row["end"] = event.end.strftime(CLOCK_FORMAT)
    if event.location:
        row["location"] = event.location
    return row


def search_calendar(args: ToolArgs) -> list[JsonRow]:
    """
    List agenda events between two days, optionally matching a text

    Args:
        args (ToolArgs): start_date, end_date, query
    Returns:
        list[JsonRow]: events in the user's time zone
    """
    first, last = day_range(args, DEFAULT_AGENDA_DAYS)
    query = (args.text("query") or "").lower()
    events = agenda_events(first, last)
    return [event_row(event) for event in events if query in event.title.lower() or query in event.location.lower()]


def free_slots(
    events: list[LocalEvent], day: date, opening: tuple[time, time], minimum: timedelta
) -> list[tuple[datetime, datetime]]:
    """
    Gaps of at least a duration between timed events within working hours of one day

    Args:
        events (list[LocalEvent]): events (any day; others are ignored)
        day (date): day
        opening (tuple[time, time]): working hours start and end
        minimum (timedelta): shortest useful gap
    Returns:
        list[tuple[datetime, datetime]]: free (start, end) pairs
    """
    cursor = datetime.combine(day, opening[0])
    closing = datetime.combine(day, opening[1])
    busy = sorted((event.start, event.end) for event in events if not event.is_all_day and event.end > cursor and event.start < closing)
    slots: list[tuple[datetime, datetime]] = []
    for busy_start, busy_end in busy:
        if busy_start - cursor >= minimum:
            slots.append((cursor, busy_start))
        cursor = max(cursor, busy_end)
    if closing - cursor >= minimum:
        slots.append((cursor, closing))
    return slots


def find_free_slots(args: ToolArgs) -> list[JsonRow]:
    """
    Find free time in the agenda within working hours

    Args:
        args (ToolArgs): start_date, end_date, duration_minutes, day_start, day_end, include_weekends
    Returns:
        list[JsonRow]: free slots (day, start, end, minutes)
    Raises:
        ToolError: when working hours are reversed
    """
    first, last = day_range(args, DEFAULT_AGENDA_DAYS)
    opening = (
        parse_clock(args.text("day_start", DEFAULT_DAY_START) or DEFAULT_DAY_START, "day_start"),
        parse_clock(args.text("day_end", DEFAULT_DAY_END) or DEFAULT_DAY_END, "day_end"),
    )
    if opening[1] <= opening[0]:
        raise ToolError("day_end must be after day_start.")
    minimum = timedelta(minutes=max(1, args.integer("duration_minutes", DEFAULT_SLOT_MINUTES)))
    weekends = args.flag("include_weekends")
    events = agenda_events(first, last)
    rows: list[JsonRow] = []
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        if day.weekday() >= SATURDAY and not weekends:
            continue
        for start, end in free_slots(events, day, opening, minimum):
            rows.append({"day": day.isoformat(), "start": start.strftime(CLOCK_FORMAT), "end": end.strftime(CLOCK_FORMAT),
                         "minutes": int((end - start).total_seconds() // 60)})
    return rows[:MAX_SLOTS]


CALENDAR_TOOLS = (
    Tool(
        "time_summary",
        "Add up logged hours over a period, per project, ISO week or day (exact totals, no need to add by hand).",
        time_summary,
        (
            ToolParam("start_date", "string", "first day, YYYY-MM-DD", required=True),
            ToolParam("end_date", "string", "last day included, YYYY-MM-DD", required=True),
            ToolParam("group_by", "string", "project (default), week or day"),
            ToolParam("project", "string", "only this project"),
        ),
        group="time",
    ),
    Tool(
        "search_calendar",
        f"List the events of the user's linked calendars (meetings, appointments) in their time zone. "
        f"Default: the next {DEFAULT_AGENDA_DAYS} days; at most {MAX_AGENDA_DAYS} days.",
        search_calendar,
        (
            ToolParam("start_date", "string", "first day, YYYY-MM-DD (default today)"),
            ToolParam("end_date", "string", "last day included, YYYY-MM-DD"),
            ToolParam("query", "string", "only events whose title or location contains this"),
        ),
        group="time",
    ),
    Tool(
        "find_free_slots",
        "Find free time between calendar events within working hours, e.g. to propose meeting times.",
        find_free_slots,
        (
            ToolParam("start_date", "string", "first day, YYYY-MM-DD (default today)"),
            ToolParam("end_date", "string", "last day included, YYYY-MM-DD"),
            ToolParam("duration_minutes", "integer", f"shortest slot (default {DEFAULT_SLOT_MINUTES})"),
            ToolParam("day_start", "string", f"working hours start, HH:MM (default {DEFAULT_DAY_START})"),
            ToolParam("day_end", "string", f"working hours end, HH:MM (default {DEFAULT_DAY_END})"),
            ToolParam("include_weekends", "boolean", "also look on Saturdays and Sundays"),
        ),
        group="time",
    ),
)
