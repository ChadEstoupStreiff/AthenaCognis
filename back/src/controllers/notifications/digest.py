"""Morning digest: once a day, unread mail and task deadlines in one message."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func

from controllers.notifications import events as ev
from db import Task, get_db

# A digest missed by more than this (backend down at digest time) is skipped.
SEND_WINDOW = timedelta(minutes=30)
DATE_FORMAT = "%A %d %B"
TIME_PATTERN_PARTS = 2
INBOX_VIEW = "inbox"
PRIORITY_VIEW = "priority"

Emitter = Callable[[str, dict[str, object]], None]


@dataclass(frozen=True)
class DigestCounts:
    """What the digest reports."""

    unread_mails: int
    priority_mails: int
    tasks_today: int
    tasks_overdue: int


def parse_time(value: object, fallback: time) -> time:
    """
    Read an `HH:MM` setting

    Args:
        value (object): stored value
        fallback (time): time when unset or invalid
    Returns:
        time: time of day
    """
    if not isinstance(value, str):
        return fallback
    parts = value.split(":")
    if len(parts) != TIME_PATTERN_PARTS or not all(part.isdigit() for part in parts):
        return fallback
    try:
        return time(int(parts[0]), int(parts[1]))
    except ValueError:
        return fallback


def _to_utc(moment: datetime, zone: ZoneInfo) -> datetime:
    """
    Convert a naive local moment to naive UTC

    Args:
        moment (datetime): naive local moment
        zone (ZoneInfo): user zone
    Returns:
        datetime: naive UTC moment
    """
    return moment.replace(tzinfo=zone).astimezone(UTC).replace(tzinfo=None)


def count_tasks(day: date, zone: ZoneInfo, now_utc: datetime) -> tuple[int, int]:
    """
    Count open tasks due on a local day, and open tasks already overdue

    Args:
        day (date): local day
        zone (ZoneInfo): user zone
        now_utc (datetime): naive UTC now
    Returns:
        tuple[int, int]: due today, overdue
    """
    start = _to_utc(datetime.combine(day, time()), zone)
    end = start + timedelta(days=1)
    with get_db() as db:
        open_tasks = db.query(func.count(Task.id)).filter(Task.completed.is_(None))
        today = open_tasks.filter(Task.end_date >= start, Task.end_date < end).scalar()
        overdue = open_tasks.filter(Task.end_date < now_utc).scalar()
    return int(today or 0), int(overdue or 0)


def count_mail() -> tuple[int, int]:
    """
    Count unread inbox and unread Priority mail

    Args:
        None
    Returns:
        tuple[int, int]: unread inbox, unread priority
    """
    from controllers.mail import store

    with store.session_scope() as session:
        counts = store.view_counts(session, [])
    return counts.get(INBOX_VIEW, 0), counts.get(PRIORITY_VIEW, 0)


def collect(day: date, zone: ZoneInfo, now_utc: datetime) -> DigestCounts:
    """
    Gather the digest numbers

    Args:
        day (date): local day
        zone (ZoneInfo): user zone
        now_utc (datetime): naive UTC now
    Returns:
        DigestCounts: numbers
    """
    unread, priority = count_mail()
    today, overdue = count_tasks(day, zone, now_utc)
    return DigestCounts(unread, priority, today, overdue)


def digest_fields(day: date, counts: DigestCounts) -> dict[str, object]:
    """
    Event fields of a digest, with a ready-to-read summary

    Args:
        day (date): local day
        counts (DigestCounts): numbers
    Returns:
        dict[str, object]: fields of `digest.daily`
    """
    lines = [
        f"📬 {counts.unread_mails} unread mail ({counts.priority_mails} priority)",
        f"✅ {counts.tasks_today} task(s) due today",
    ]
    if counts.tasks_overdue:
        lines.append(f"🔥 {counts.tasks_overdue} overdue task(s)")
    return {
        "date": day.strftime(DATE_FORMAT),
        "unread_mails": counts.unread_mails,
        "priority_mails": counts.priority_mails,
        "tasks_today": counts.tasks_today,
        "tasks_overdue": counts.tasks_overdue,
        "summary": "\n".join(lines),
    }


class DigestClock:
    """Sends the digest once per local day, shortly after the digest time."""

    def __init__(self) -> None:
        """
        Start with no digest sent
        """
        self.last_day: date | None = None

    def is_due(self, now_local: datetime, digest_time: time) -> bool:
        """
        Tell whether the digest of today should go now

        Args:
            now_local (datetime): naive local now
            digest_time (time): digest time of day
        Returns:
            bool: True once per day, within SEND_WINDOW after the digest time
        """
        scheduled = datetime.combine(now_local.date(), digest_time)
        in_window = scheduled <= now_local < scheduled + SEND_WINDOW
        return in_window and self.last_day != now_local.date()

    def check(
        self, now_utc: datetime, zone: ZoneInfo, digest_time: time, send: Emitter
    ) -> bool:
        """
        Emit `digest.daily` when due

        Args:
            now_utc (datetime): naive UTC now
            zone (ZoneInfo): user zone
            digest_time (time): digest time of day
            send (Emitter): event emitter
        Returns:
            bool: True when emitted
        """
        now_local = now_utc.replace(tzinfo=UTC).astimezone(zone).replace(tzinfo=None)
        if not self.is_due(now_local, digest_time):
            return False
        self.last_day = now_local.date()
        day = now_local.date()
        send(ev.DAILY_DIGEST, digest_fields(day, collect(day, zone, now_utc)))
        return True
