"""Manual activity entries: what the user wrote they did on a day, in Markdown."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select

from controllers.activity.base import JsonDict, TimeRange, to_naive_utc
from controllers.activity.common import session_scope, typed_column
from db import ManualActivity

DAY_FORMAT = "%Y-%m-%d"
# Generous: a long day journal, far below the MEDIUMTEXT limit.
MAX_CONTENT_CHARS = 100_000


class InvalidEntryError(ValueError):
    """Day or content of a manual entry cannot be stored."""


@dataclass(frozen=True)
class ManualEntry:
    """One day of manual activity."""

    day: str
    occurred_at: datetime
    content: str
    updated_at: datetime

    def view(self) -> JsonDict:
        """
        Serialize for the API

        Returns:
            JsonDict: day, occurred_at, content, updated_at
        """
        return {
            "day": self.day,
            "occurred_at": self.occurred_at.isoformat(),
            "content": self.content,
            "updated_at": self.updated_at.isoformat(),
        }


def parse_day(text: str) -> str:
    """
    Validate a local day

    Args:
        text (str): "YYYY-MM-DD"
    Returns:
        str: same day, canonical form
    Raises:
        InvalidEntryError: not a calendar day
    """
    try:
        return datetime.strptime(text, DAY_FORMAT).date().strftime(DAY_FORMAT)
    except ValueError as error:
        raise InvalidEntryError(f"Day '{text}' is not a YYYY-MM-DD date.") from error


def entry_of(row: ManualActivity) -> ManualEntry:
    """
    Copy a row out of its session

    Args:
        row (ManualActivity): row
    Returns:
        ManualEntry: entry
    """
    return ManualEntry(row.day, row.occurred_at, row.content, row.updated_at)


def get_entry(day: str) -> ManualEntry | None:
    """
    Read the entry of one day

    Args:
        day (str): local day "YYYY-MM-DD"
    Returns:
        ManualEntry | None: entry, None when nothing written
    Raises:
        InvalidEntryError: malformed day
    """
    key = parse_day(day)
    with session_scope() as session:
        row = session.get(ManualActivity, key)
        return entry_of(row) if row is not None else None


def entries_in(window: TimeRange) -> list[ManualEntry]:
    """
    Read the entries standing inside a window

    Args:
        window (TimeRange): time window
    Returns:
        list[ManualEntry]: entries, oldest first
    """
    moment = typed_column(ManualActivity.occurred_at, datetime)
    with session_scope() as session:
        rows = session.scalars(
            select(ManualActivity)
            .where(moment >= window.start, moment < window.end)
            .order_by(moment)
        ).all()
        return [entry_of(row) for row in rows]


def count_entries() -> int:
    """
    Count the days written

    Returns:
        int: entries stored
    """
    with session_scope() as session:
        return int(session.scalar(select(func.count()).select_from(ManualActivity)) or 0)


def save_entry(day: str, content: str, occurred_at: datetime) -> ManualEntry | None:
    """
    Store the entry of a day; blank content deletes it

    Args:
        day (str): local day "YYYY-MM-DD"
        content (str): Markdown
        occurred_at (datetime): moment of the entry in the feed (naive = UTC)
    Returns:
        ManualEntry | None: stored entry, None when deleted
    Raises:
        InvalidEntryError: malformed day or content too long
    """
    key = parse_day(day)
    if len(content) > MAX_CONTENT_CHARS:
        raise InvalidEntryError(f"Entry cannot exceed {MAX_CONTENT_CHARS} characters.")
    if not content.strip():
        delete_entry(key)
        return None
    with session_scope() as session:
        row = session.get(ManualActivity, key) or ManualActivity(day=key)
        row.occurred_at = to_naive_utc(occurred_at)
        row.content = content
        row.updated_at = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
        session.add(row)
        session.commit()
        return entry_of(row)


def delete_entry(day: str) -> None:
    """
    Delete the entry of a day (no-op when none)

    Args:
        day (str): local day "YYYY-MM-DD"
    Returns:
        None
    Raises:
        InvalidEntryError: malformed day
    """
    key = parse_day(day)
    with session_scope() as session:
        row = session.get(ManualActivity, key)
        if row is None:
            return
        session.delete(row)
        session.commit()

