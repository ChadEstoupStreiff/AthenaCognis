"""Read a manual day entry: timed headings split it into blocks carrying tags, people, durations, tasks and links."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

MINUTES_PER_HOUR = 60
HOURS_PER_DAY = 24
MINUTES_PER_DAY = HOURS_PER_DAY * MINUTES_PER_HOUR

# "## 09:30 Title", "## 9h30–11h Title", "### 14:00 - 15:30 Title"
TIME = r"(\d{1,2})[:h](\d{2})"
TIMED_HEADING = re.compile(
    rf"^#{{1,6}}\s+{TIME}(?:\s*(?:-|–|—|to)\s*{TIME})?(?!\d)\s*(.*)$"
)
FENCE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE = re.compile(r"`[^`]*`")
# Marks stand alone: "#tag" not "page#anchor", "@bob" not "bob@x.org".
TAG = re.compile(r"(?<!\S)#([^\W\d_][\w/-]*)")
PERSON = re.compile(r"(?<!\S)@([^\W\d_][\w.-]*)")
MARK_TAIL = "-/."
# "~2h", "~1h30", "~1h30m", "~1.5h", "~45m", "~45min"
DURATION = re.compile(
    r"(?<!\S)~(?:(\d+(?:[.,]\d+)?)h(?:(\d{1,2})m?)?|(\d+)m(?:in)?)(?!\w)"
)
TASK = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s+(.+?)\s*$")
URL = re.compile(r"https?://[^\s<>()\[\]]+")
URL_TAIL = ".,;:!?'\""
DONE_MARKS = "xX"


@dataclass(frozen=True)
class TimeSpan:
    """Time of a block, in minutes after local midnight."""

    start: int
    end: int | None = None

    @property
    def minutes(self) -> int | None:
        """
        Length of the span; an end before the start crosses midnight

        Returns:
            int | None: minutes, None without end
        """
        if self.end is None:
            return None
        return (self.end - self.start) % MINUTES_PER_DAY


@dataclass(frozen=True)
class Tasks:
    """Checkbox items of a block."""

    done: tuple[str, ...] = ()
    open: tuple[str, ...] = ()


@dataclass(frozen=True)
class EntryBlock:
    """One part of a day entry: the text before any timed heading, or one timed heading and its body."""

    heading: str
    body: str
    span: TimeSpan | None
    tags: tuple[str, ...]
    people: tuple[str, ...]
    duration: int | None
    tasks: Tasks
    link: str | None


@dataclass(frozen=True)
class RawSection:
    """Lines of one block before reading its marks."""

    span: TimeSpan | None
    heading: str
    lines: list[str]


def clock_minutes(hour: str | None, minute: str | None) -> int | None:
    """
    Convert a clock time to minutes after midnight

    Args:
        hour (str | None): hours text
        minute (str | None): minutes text
    Returns:
        int | None: minutes, None when missing or not a clock time
    """
    if hour is None or minute is None:
        return None
    hours, minutes = int(hour), int(minute)
    if hours >= HOURS_PER_DAY or minutes >= MINUTES_PER_HOUR:
        return None
    return hours * MINUTES_PER_HOUR + minutes


def timed_heading(line: str) -> RawSection | None:
    """
    Read a heading starting with a time

    Args:
        line (str): Markdown line
    Returns:
        RawSection | None: empty section with span and heading text, None when not a timed heading
    """
    match = TIMED_HEADING.match(line.strip())
    if match is None:
        return None
    start_hour, start_minute, end_hour, end_minute, text = match.groups()
    start = clock_minutes(start_hour, start_minute)
    if start is None:
        return None
    end = clock_minutes(end_hour, end_minute)
    if end_hour is not None and end is None:
        return None
    return RawSection(TimeSpan(start, end), text.strip(), [])


def split_sections(content: str) -> list[RawSection]:
    """
    Split an entry at its timed headings (outside code fences)

    Args:
        content (str): Markdown
    Returns:
        list[RawSection]: leading untimed section first, then one per timed heading
    """
    sections = [RawSection(None, "", [])]
    in_fence = False
    for line in content.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
        section = None if in_fence else timed_heading(line)
        if section is None:
            sections[-1].lines.append(line)
        else:
            sections.append(section)
    return sections


def prose(lines: Iterable[str]) -> list[str]:
    """
    Keep the lines marks are read from: no fenced code, no inline code

    Args:
        lines (Iterable[str]): Markdown lines
    Returns:
        list[str]: prose lines
    """
    kept: list[str] = []
    in_fence = False
    for line in lines:
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            kept.append(INLINE_CODE.sub("", line))
    return kept


def find_marks(pattern: re.Pattern[str], text: str) -> tuple[str, ...]:
    """
    Collect the distinct marks of one kind, first-seen order

    Args:
        pattern (re.Pattern[str]): mark pattern, name in group 1
        text (str): prose
    Returns:
        tuple[str, ...]: names, without trailing punctuation
    """
    names = (match.group(1).rstrip(MARK_TAIL) for match in pattern.finditer(text))
    return tuple(dict.fromkeys(name for name in names if name))


def duration_minutes(match: re.Match[str]) -> int:
    """
    Convert one duration mark to minutes

    Args:
        match (re.Match[str]): DURATION match
    Returns:
        int: minutes
    """
    hours, extra_minutes, minutes = match.groups()
    if minutes is not None:
        return int(minutes)
    total = float(hours.replace(",", ".")) * MINUTES_PER_HOUR
    return round(total) + int(extra_minutes or 0)


def explicit_duration(text: str) -> int | None:
    """
    Sum the duration marks of a text

    Args:
        text (str): prose
    Returns:
        int | None: minutes, None without any mark
    """
    matches = list(DURATION.finditer(text))
    if not matches:
        return None
    return sum(duration_minutes(match) for match in matches)


def find_tasks(lines: Iterable[str]) -> Tasks:
    """
    Collect the checkbox items

    Args:
        lines (Iterable[str]): prose lines
    Returns:
        Tasks: done and open items
    """
    done: list[str] = []
    pending: list[str] = []
    for line in lines:
        match = TASK.match(line)
        if match is not None:
            (done if match.group(1) in DONE_MARKS else pending).append(match.group(2))
    return Tasks(tuple(done), tuple(pending))


def find_link(text: str) -> str | None:
    """
    Find the first web link of a text

    Args:
        text (str): prose
    Returns:
        str | None: URL, None when none
    """
    match = URL.search(text)
    return match.group(0).rstrip(URL_TAIL) if match is not None else None


def clean_heading(heading: str) -> str:
    """
    Strip tag, person and duration marks from a heading

    Args:
        heading (str): heading text after its time
    Returns:
        str: plain title, "" when only marks
    """
    for pattern in (TAG, PERSON, DURATION):
        heading = pattern.sub("", heading)
    return " ".join(heading.split())


def read_section(section: RawSection) -> EntryBlock:
    """
    Read the marks of one section

    Args:
        section (RawSection): heading, span and lines
    Returns:
        EntryBlock: block
    """
    lines = prose([section.heading, *section.lines])
    text = "\n".join(lines)
    span_minutes = section.span.minutes if section.span is not None else None
    explicit = explicit_duration(text)
    return EntryBlock(
        heading=section.heading,
        body="\n".join(section.lines).strip(),
        span=section.span,
        tags=find_marks(TAG, text),
        people=find_marks(PERSON, text),
        duration=explicit if explicit is not None else span_minutes,
        tasks=find_tasks(lines),
        link=find_link(text),
    )


def parse_entry(content: str) -> list[EntryBlock]:
    """
    Split a day entry into blocks

    Args:
        content (str): Markdown
    Returns:
        list[EntryBlock]: untimed leading text (when not blank), then one block per timed heading
    """
    leading, *timed = split_sections(content)
    blocks = [read_section(section) for section in timed]
    if "\n".join(leading.lines).strip():
        blocks.insert(0, read_section(leading))
    return blocks


def format_minutes(minutes: int) -> str:
    """
    Format a duration

    Args:
        minutes (int): minutes
    Returns:
        str: e.g. "1h30", "2h", "45m"
    """
    hours, rest = divmod(minutes, MINUTES_PER_HOUR)
    if hours == 0:
        return f"{rest}m"
    return f"{hours}h{rest:02d}" if rest else f"{hours}h"


def format_clock(minutes: int) -> str:
    """
    Format minutes after midnight as a clock time

    Args:
        minutes (int): minutes after midnight
    Returns:
        str: "HH:MM"
    """
    hours, rest = divmod(minutes, MINUTES_PER_HOUR)
    return f"{hours:02d}:{rest:02d}"
