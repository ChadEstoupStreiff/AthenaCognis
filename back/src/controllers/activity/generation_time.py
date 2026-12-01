"""Time entries of a daily generation: projects and tags catalog, LLM answer parsing."""

import json
import logging
import unicodedata
from dataclasses import dataclass
from datetime import datetime, time

from controllers.activity.generation import CLOCK_FORMAT, MINUTES_PER_HOUR, strip_fence

LOGGER = logging.getLogger(__name__)

HOURS_DECIMALS = 2
LIST_SEPARATOR = ","


@dataclass(frozen=True)
class Catalog:
    """Projects and tags the LLM may give to time entries."""

    # (name, description) of each project the user can pick.
    projects: tuple[tuple[str, str], ...] = ()
    tags: tuple[str, ...] = ()

    def text(self) -> str:
        """
        Render the lists for the LLM

        Returns:
            str: "Projects:" and "Tags:" bullet lists
        """
        projects = [
            f"- {name}: {one_line(description)}" if description.strip() else f"- {name}"
            for name, description in self.projects
        ]
        tags = [f"- {name}" for name in self.tags]
        return "\n".join(
            ["Projects:", *(projects or ["(none)"]), "Tags:", *(tags or ["(none)"])]
        )

    def pick_projects(self, raw: object) -> tuple[str, ...]:
        """
        Keep the known projects of an LLM list (case-insensitive)

        Args:
            raw (object): JSON value
        Returns:
            tuple[str, ...]: canonical names, without duplicates
        """
        return pick_known(raw, [name for name, _ in self.projects])

    def pick_tags(self, raw: object) -> tuple[str, ...]:
        """
        Keep the known tags of an LLM list (case-insensitive)

        Args:
            raw (object): JSON value
        Returns:
            tuple[str, ...]: canonical names, without duplicates
        """
        return pick_known(raw, list(self.tags))


def one_line(text: str) -> str:
    """
    Collapse the whitespace and line breaks of a text

    Args:
        text (str): text
    Returns:
        str: single line, words separated by one space
    """
    return " ".join(text.split())


def name_key(name: str) -> str:
    """
    Matching key of a name: letters and digits only, case-folded

    Emoji, variation selectors and punctuation are dropped, since models
    rarely echo them byte for byte ("⚙️ Formation" ↔ "Formation").

    Args:
        name (str): project or tag name
    Returns:
        str: key, the case-folded trimmed name when it has no letter or digit
    """
    folded = unicodedata.normalize("NFKC", name).casefold().strip()
    return "".join(char for char in folded if char.isalnum()) or folded


def pick_known(raw: object, known: list[str]) -> tuple[str, ...]:
    """
    Keep the names of a JSON list that match a known name (see name_key)

    Args:
        raw (object): JSON value (list of names expected)
        known (list[str]): canonical names
    Returns:
        tuple[str, ...]: canonical names, in answer order, without duplicates
    """
    if not isinstance(raw, list):
        return ()
    canonical = {name_key(name): name for name in known}
    picked: list[str] = []
    for item in raw:
        name = canonical.get(name_key(str(item)))
        if name is None:
            LOGGER.info("Unknown project or tag dropped from time entry: %s", item)
        elif name not in picked:
            picked.append(name)
    return tuple(picked)


def text_list(raw: object) -> tuple[str, ...]:
    """
    Read a JSON list of names, or a comma-separated string

    Args:
        raw (object): JSON value
    Returns:
        tuple[str, ...]: trimmed non-empty names, without duplicates
    """
    if isinstance(raw, str):
        items: list[object] = list(raw.split(LIST_SEPARATOR))
    elif isinstance(raw, list):
        items = raw
    else:
        return ()
    names = (str(item).strip() for item in items if item is not None)
    return tuple(dict.fromkeys(name for name in names if name))


def text_value(raw: object) -> str:
    """
    Read an optional JSON text value

    Args:
        raw (object): JSON value
    Returns:
        str: trimmed text, "" when missing or null
    """
    return str(raw).strip() if raw is not None else ""


@dataclass(frozen=True)
class TimeEntry:
    """Time block proposed by the LLM (local times)."""

    start: time
    end: time
    title: str
    description: str
    projects: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    attendees: tuple[str, ...] = ()
    location: str = ""

    @property
    def hours(self) -> float:
        """
        Length of the block

        Returns:
            float: hours, rounded to HOURS_DECIMALS
        """
        minutes = (self.end.hour - self.start.hour) * MINUTES_PER_HOUR + (
            self.end.minute - self.start.minute
        )
        return round(minutes / MINUTES_PER_HOUR, HOURS_DECIMALS)


def parse_clock(value: object) -> time | None:
    """
    Read an "HH:MM" clock value

    Args:
        value (object): raw value
    Returns:
        time | None: time, None when malformed
    """
    try:
        return datetime.strptime(str(value).strip(), CLOCK_FORMAT).time()
    except ValueError:
        return None


def time_entry(item: object, catalog: Catalog) -> TimeEntry | None:
    """
    Read one proposed time block

    Args:
        item (object): JSON item
        catalog (Catalog): projects and tags allowed
    Returns:
        TimeEntry | None: block, None when malformed or not positive
    """
    if not isinstance(item, dict):
        return None
    start, end = parse_clock(item.get("start")), parse_clock(item.get("end"))
    title = str(item.get("title") or "").strip()
    if start is None or end is None or end <= start or not title:
        return None
    return TimeEntry(
        start,
        end,
        title,
        text_value(item.get("description")),
        catalog.pick_projects(item.get("projects")),
        catalog.pick_tags(item.get("tags")),
        text_list(item.get("attendees")),
        text_value(item.get("location")),
    )


def parse_time_entries(answer: str, catalog: Catalog) -> list[TimeEntry]:
    """
    Read the time blocks of an LLM answer, dropping malformed and overlapping ones

    Args:
        answer (str): raw answer (JSON array, maybe fenced)
        catalog (Catalog): projects and tags allowed (unknown names dropped)
    Returns:
        list[TimeEntry]: blocks by start time
    Raises:
        ValueError: answer is not JSON
        TypeError: answer is not a JSON array
    """
    try:
        data = json.loads(strip_fence(answer))
    except json.JSONDecodeError as error:
        raise ValueError(f"Time entries answer is not JSON: {error}") from error
    if not isinstance(data, list):
        raise TypeError("Time entries answer is not a JSON array.")
    entries = sorted(
        (entry for item in data if (entry := time_entry(item, catalog)) is not None),
        key=lambda entry: entry.start,
    )
    kept: list[TimeEntry] = []
    for entry in entries:
        if kept and entry.start < kept[-1].end:
            LOGGER.info("Overlapping time entry dropped: %s", entry.title)
            continue
        kept.append(entry)
    return kept
