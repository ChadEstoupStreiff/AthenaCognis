"""Manual data source: what the user wrote they did on a day, in Markdown."""

from datetime import timedelta

from controllers.activity.base import (
    SUMMARY_CONTENT,
    Activity,
    ContentField,
    DataSource,
    SourceDescriptor,
    TimeRange,
)
from controllers.activity.common import excerpt
from controllers.activity.manual_entries import ManualEntry, count_entries, entries_in
from controllers.activity.manual_markdown import (
    MINUTES_PER_HOUR,
    EntryBlock,
    clean_heading,
    format_clock,
    format_minutes,
    parse_entry,
)

MANUAL_DESCRIPTOR = SourceDescriptor(
    "manual",
    "Manual",
    "pi pi-pencil",
    "What you write you did today (or any day), in Markdown.",
    "athenacognis",
)
ENTRY_KIND = "journal"
TIMED_KIND = "session"
# Local hour the stored moment of a day stands at (the editor saves local noon).
ENTRY_HOUR = 12
TASK_SEPARATOR = "; "
LIST_SEPARATOR = ", "
DEFAULT_TITLE = "Manual entry"
TITLE_CHARS = 80
HEADING_MARKS = "# "

MANUAL_CONTENT = [ContentField(SUMMARY_CONTENT, "Written text")]


def entry_title(content: str) -> str:
    """
    Title of an entry: its first non-blank line, without heading marks

    Args:
        content (str): Markdown
    Returns:
        str: short title, DEFAULT_TITLE when the first line has no text
    """
    first = next((line for line in content.splitlines() if line.strip()), "")
    return excerpt(first.strip().lstrip(HEADING_MARKS), TITLE_CHARS) or DEFAULT_TITLE


def block_title(block: EntryBlock) -> str:
    """
    Title of a block: its heading without marks, else its first line

    Args:
        block (EntryBlock): block
    Returns:
        str: short title
    """
    if block.span is None:
        return entry_title(block.body)
    return excerpt(clean_heading(block.heading), TITLE_CHARS) or DEFAULT_TITLE


def block_details(day: str, block: EntryBlock) -> dict[str, str]:
    """
    Details of a block: day, times, duration, tags and tasks (only those present)

    Args:
        day (str): local day "YYYY-MM-DD"
        block (EntryBlock): block
    Returns:
        dict[str, str]: details
    """
    details = {"day": day}
    if block.span is not None:
        details["start"] = format_clock(block.span.start)
        if block.span.end is not None:
            details["end"] = format_clock(block.span.end)
    if block.duration is not None:
        details["duration"] = format_minutes(block.duration)
    if block.tags:
        details["tags"] = LIST_SEPARATOR.join(block.tags)
    if block.tasks.done:
        details["tasks_done"] = TASK_SEPARATOR.join(block.tasks.done)
    if block.tasks.open:
        details["tasks_open"] = TASK_SEPARATOR.join(block.tasks.open)
    return details


def block_activity(entry: ManualEntry, block: EntryBlock, index: int) -> Activity:
    """
    Build the activity of one block of a written day

    Args:
        entry (ManualEntry): entry the block comes from
        block (EntryBlock): block
        index (int): position among the timed blocks, 0 for the untimed one
    Returns:
        Activity: normalized activity, block text as summary
    """
    noon = ENTRY_HOUR * MINUTES_PER_HOUR
    start = block.span.start if block.span is not None else noon
    return Activity(
        id=f"manual:{entry.day}" if index == 0 else f"manual:{entry.day}:{index}",
        source=MANUAL_DESCRIPTOR.key,
        kind=ENTRY_KIND if block.span is None else TIMED_KIND,
        occurred_at=entry.occurred_at + timedelta(minutes=start - noon),
        title=block_title(block),
        summary=block.body,
        actors=block.people,
        link=block.link,
        details=block_details(entry.day, block),
    )


def entry_activities(entry: ManualEntry) -> list[Activity]:
    """
    Build the activities of one written day: untimed text, then one per timed heading

    Args:
        entry (ManualEntry): entry
    Returns:
        list[Activity]: activities
    """
    activities: list[Activity] = []
    timed_index = 0
    for block in parse_entry(entry.content):
        if block.span is not None:
            timed_index += 1
        activities.append(
            block_activity(entry, block, timed_index if block.span else 0)
        )
    return activities


class ManualDataSource(DataSource):
    """Days written by hand on the Activity page."""

    descriptor = MANUAL_DESCRIPTOR

    def is_configured(self) -> bool:
        """
        Manual entries are built in

        Returns:
            bool: always True
        """
        return True

    def detail(self) -> str:
        """
        Count the days written

        Returns:
            str: e.g. "3 days written"
        """
        count = count_entries()
        return f"{count} day{'s' if count != 1 else ''} written"

    def content_fields(self) -> list[ContentField]:
        """
        Content a written day can carry

        Returns:
            list[ContentField]: content fields
        """
        return MANUAL_CONTENT

    def collect(self, window: TimeRange) -> list[Activity]:
        """
        Read the days written inside the window

        Args:
            window (TimeRange): time window
        Returns:
            list[Activity]: one activity per written day
        """
        return [
            activity
            for entry in entries_in(window)
            for activity in entry_activities(entry)
        ]
