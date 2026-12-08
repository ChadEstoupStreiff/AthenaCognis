"""Pick the routes an event goes through and render their text."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from string import Formatter

from controllers.notifications.config import Condition, Route
from controllers.notifications.events import BUILTIN_BY_KEY, TEST_EVENT, Event
from controllers.notifications.style import label_of

WILDCARD = "*"
GROUP_SUFFIX = ".*"
EVENT_FIELD = "event"
MAX_TITLE_CHARS = 250
# Same bound as event fields (dispatcher.MAX_FIELD_CHARS); channels crop to their own caps.
MAX_MESSAGE_CHARS = 12_000


@dataclass(frozen=True)
class Message:
    """Text one route sends for one event."""

    title: str
    body: str
    priority: str


class _KeepMissing(dict[str, str]):
    """Mapping that leaves unknown `{placeholders}` untouched."""

    def __missing__(self, key: str) -> str:
        """
        Give back the placeholder itself

        Args:
            key (str): placeholder name
        Returns:
            str: `{key}`
        """
        return f"{{{key}}}"


def listens_to(route: Route, event_key: str) -> bool:
    """
    Tell whether a route listens to an event kind (`*` = all but tests, `mail.*` = a group)

    Args:
        route (Route): route
        event_key (str): event kind
    Returns:
        bool: True when listed
    """
    for wanted in route.events:
        if wanted == event_key:
            return True
        if wanted == WILDCARD and event_key != TEST_EVENT:
            return True
        if wanted.endswith(GROUP_SUFFIX) and event_key.startswith(wanted[:-1]):
            return True
    return False


def holds(condition: Condition, fields: dict[str, str]) -> bool:
    """
    Check one condition on the event fields (case ignored, missing field = empty text)

    Args:
        condition (Condition): condition
        fields (dict[str, str]): event fields
    Returns:
        bool: True when it holds
    """
    actual = fields.get(condition.field, "").lower()
    expected = condition.value.lower()
    if condition.operator == "contains":
        return expected in actual
    if condition.operator == "not_contains":
        return expected not in actual
    if condition.operator == "equals":
        return actual == expected
    if condition.operator == "not_equals":
        return actual != expected
    if condition.operator == "starts_with":
        return actual.startswith(expected)
    return (
        re.search(condition.value, fields.get(condition.field, ""), re.IGNORECASE)
        is not None
    )


def matches(route: Route, event: Event) -> bool:
    """
    Tell whether an event goes through a route

    Args:
        route (Route): route
        event (Event): event
    Returns:
        bool: True when enabled, listening and its conditions hold
    """
    if not route.enabled or not listens_to(route, event.key):
        return False
    if not route.conditions:
        return True
    results = (holds(condition, event.fields) for condition in route.conditions)
    return all(results) if route.match == "all" else any(results)


def matching_routes(routes: Sequence[Route], event: Event) -> list[Route]:
    """
    Keep the routes an event goes through

    Args:
        routes (Sequence[Route]): configured routes
        event (Event): event
    Returns:
        list[Route]: matching routes, in order
    """
    return [route for route in routes if matches(route, event)]


def render(template: str, event: Event) -> str:
    """
    Fill `{field}` placeholders with event fields (a malformed template is sent as is)

    Args:
        template (str): text with placeholders
        event (Event): event
    Returns:
        str: rendered text
    """
    values = _KeepMissing({**event.fields, EVENT_FIELD: event.key})
    try:
        return template.format_map(values)
    except (ValueError, IndexError, AttributeError):
        return template


def _placeholders(line: str) -> list[str]:
    """
    Names of the `{placeholders}` of a template line

    Args:
        line (str): template line
    Returns:
        list[str]: names, empty for a malformed line
    """
    try:
        return [name for _, name, _, _ in Formatter().parse(line) if name]
    except ValueError:
        return []


def _is_blank_line(line: str, event: Event) -> bool:
    """
    Tell whether every placeholder of a line has an empty value

    Args:
        line (str): template line
        event (Event): event
    Returns:
        bool: True when the line only holds empty fields (unknown ones count as filled)
    """
    names = _placeholders(line)
    return bool(names) and all(event.fields.get(name) == "" for name in names)


def render_lines(template: str, event: Event) -> str:
    """
    Render a template, dropping lines whose fields are all empty

    Args:
        template (str): text with placeholders, one item per line
        event (Event): event
    Returns:
        str: rendered text
    """
    lines = template.split("\n")
    kept = (render(line, event) for line in lines if not _is_blank_line(line, event))
    return "\n".join(kept)


def default_templates(event_key: str) -> tuple[str, str]:
    """
    Title and message used when a route leaves them empty

    Args:
        event_key (str): event kind
    Returns:
        tuple[str, str]: title template, message template
    """
    known = BUILTIN_BY_KEY.get(event_key)
    if known is None:
        return "{title}", "{message}"
    return known.default_title, known.default_message


def compose(route: Route, event: Event) -> Message:
    """
    Build the text a route sends for an event

    Args:
        route (Route): route
        event (Event): event
    Returns:
        Message: title, body, priority
    """
    default_title, default_message = default_templates(event.key)
    title = render_lines(route.title or default_title, event).strip()
    title = title or label_of(event.key)
    body = render_lines(route.message or default_message, event).strip()
    return Message(title[:MAX_TITLE_CHARS], body[:MAX_MESSAGE_CHARS], route.priority)
