"""Notification settings: endpoints and routes, parsed from stored JSON."""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

ENABLED_KEY = "notifications_enabled"
ENDPOINTS_KEY = "notification_endpoints"
ROUTES_KEY = "notification_routes"

MAX_ID_CHARS = 64
MAX_TEMPLATE_CHARS = 2_000
APP_ENDPOINT_KIND = "app"
WEB_PUSH_ENDPOINT_KIND = "webpush"
URL_SCHEMES = ("http://", "https://")
PRIORITIES = ("low", "normal", "high")
DEFAULT_PRIORITY = "normal"
OPERATORS = (
    "contains",
    "not_contains",
    "equals",
    "not_equals",
    "starts_with",
    "regex",
)
MATCH_MODES = ("all", "any")

Item = TypeVar("Item")
Json = dict[str, object]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EndpointField:
    """One setting of an endpoint kind, rendered as a form field."""

    key: str
    label: str
    required: bool = True
    secret: bool = False
    is_url: bool = False
    placeholder: str = ""

    def view(self) -> Json:
        """
        Serialize for the settings page

        Args:
            None
        Returns:
            Json: field description
        """
        return {
            "key": self.key,
            "label": self.label,
            "required": self.required,
            "secret": self.secret,
            "is_url": self.is_url,
            "placeholder": self.placeholder,
        }


@dataclass(frozen=True)
class EndpointKind:
    """One delivery channel (ntfy, Discord, webhook...)."""

    key: str
    label: str
    fields: tuple[EndpointField, ...]

    def view(self) -> Json:
        """
        Serialize for the settings page

        Args:
            None
        Returns:
            Json: kind description
        """
        return {
            "key": self.key,
            "label": self.label,
            "fields": [field.view() for field in self.fields],
        }


# Tapping the phone notification opens this address; its /logo.png becomes the icon.
OPEN_URL_FIELD = EndpointField(
    "click",
    "AthenaCognis URL (opened on tap)",
    required=False,
    is_url=True,
    placeholder="https://athena.example",
)

ENDPOINT_KINDS: tuple[EndpointKind, ...] = (
    EndpointKind(APP_ENDPOINT_KIND, "In-app (bell)", ()),
    EndpointKind(WEB_PUSH_ENDPOINT_KIND, "Web push (subscribed devices)", ()),
    EndpointKind(
        "ntfy",
        "ntfy",
        (
            EndpointField(
                "server", "Server", is_url=True, placeholder="https://ntfy.sh"
            ),
            EndpointField("topic", "Topic", placeholder="my-athena-alerts"),
            EndpointField("token", "Access token", required=False, secret=True),
            OPEN_URL_FIELD,
        ),
    ),
    EndpointKind(
        "gotify",
        "Gotify",
        (
            EndpointField(
                "server", "Server", is_url=True, placeholder="https://gotify.example"
            ),
            EndpointField("token", "Application token", secret=True),
            OPEN_URL_FIELD,
        ),
    ),
    EndpointKind(
        "discord",
        "Discord",
        (EndpointField("url", "Webhook URL", secret=True, is_url=True),),
    ),
    EndpointKind(
        "slack",
        "Slack",
        (EndpointField("url", "Webhook URL", secret=True, is_url=True),),
    ),
    EndpointKind(
        "telegram",
        "Telegram",
        (
            EndpointField("bot_token", "Bot token", secret=True),
            EndpointField("chat_id", "Chat ID"),
        ),
    ),
    EndpointKind(
        "email",
        "Email",
        (
            EndpointField("account_id", "Send from mail account"),
            EndpointField("to", "Send to", placeholder="me@example.org"),
        ),
    ),
    EndpointKind(
        "webhook",
        "Webhook (JSON POST)",
        (
            EndpointField("url", "URL", is_url=True, placeholder="https://…"),
            EndpointField(
                "authorization",
                "Authorization header",
                required=False,
                secret=True,
                placeholder="Bearer …",
            ),
        ),
    ),
)

KIND_BY_KEY: dict[str, EndpointKind] = {kind.key: kind for kind in ENDPOINT_KINDS}


@dataclass(frozen=True)
class Endpoint:
    """One configured destination."""

    id: str
    name: str
    kind: str
    enabled: bool
    options: dict[str, str]


@dataclass(frozen=True)
class Condition:
    """One filter on an event field."""

    field: str
    operator: str
    value: str


@dataclass(frozen=True)
class Route:
    """Which events go to which endpoints, with what text."""

    id: str
    name: str
    enabled: bool
    events: tuple[str, ...]
    conditions: tuple[Condition, ...]
    match: str
    endpoints: tuple[str, ...]
    priority: str
    title: str
    message: str


def _text(entry: Json, key: str, limit: int = MAX_TEMPLATE_CHARS) -> str:
    """
    Read a stripped text value, cut to a length

    Args:
        entry (Json): stored item
        key (str): value name
        limit (int): maximum length
    Returns:
        str: text, empty when missing or not a string
    """
    value = entry.get(key)
    return value.strip()[:limit] if isinstance(value, str) else ""


def _strings(value: object) -> tuple[str, ...]:
    """
    Read a list of non-empty strings

    Args:
        value (object): stored value
    Returns:
        tuple[str, ...]: strings, empty when not a list
    """
    if not isinstance(value, list):
        return ()
    return tuple(
        item.strip() for item in value if isinstance(item, str) and item.strip()
    )


def _identity(entry: object) -> tuple[Json, str, str] | None:
    """
    Read the id and name every stored item has

    Args:
        entry (object): stored item
    Returns:
        tuple[Json, str, str] | None: item, id, name; None when either is missing
    """
    if not isinstance(entry, dict):
        return None
    item_id = _text(entry, "id", MAX_ID_CHARS)
    name = _text(entry, "name")
    return (entry, item_id, name) if item_id and name else None


def _endpoint_options(kind: EndpointKind, raw: object) -> dict[str, str] | None:
    """
    Validate the options of an endpoint against its kind

    Args:
        kind (EndpointKind): endpoint kind
        raw (object): stored options
    Returns:
        dict[str, str] | None: options, None when a required one is missing or a URL is bad
    """
    stored = raw if isinstance(raw, dict) else {}
    options = {field.key: _text(stored, field.key) for field in kind.fields}
    for field in kind.fields:
        value = options[field.key]
        if field.required and not value:
            return None
        if field.is_url and value and not value.lower().startswith(URL_SCHEMES):
            return None
    return options


def parse_endpoint(entry: object) -> Endpoint | None:
    """
    Validate one stored endpoint

    Args:
        entry (object): stored item
    Returns:
        Endpoint | None: endpoint, None when invalid
    """
    identity = _identity(entry)
    if identity is None:
        return None
    item, endpoint_id, name = identity
    kind = KIND_BY_KEY.get(_text(item, "kind"))
    if kind is None:
        return None
    options = _endpoint_options(kind, item.get("options"))
    if options is None:
        return None
    return Endpoint(
        endpoint_id, name, kind.key, item.get("enabled") is not False, options
    )


def parse_condition(entry: object) -> Condition | None:
    """
    Validate one stored condition

    Args:
        entry (object): stored item
    Returns:
        Condition | None: condition, None when invalid
    """
    if not isinstance(entry, dict):
        return None
    field = _text(entry, "field", MAX_ID_CHARS)
    operator = _text(entry, "operator")
    if not field or operator not in OPERATORS:
        return None
    value = entry.get("value")
    text = value[:MAX_TEMPLATE_CHARS] if isinstance(value, str) else ""
    if operator == "regex" and not _is_regex(text):
        return None
    return Condition(field, operator, text)


def _is_regex(pattern: str) -> bool:
    """
    Tell whether a text compiles as a regular expression

    Args:
        pattern (str): pattern
    Returns:
        bool: True when valid
    """
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


def parse_route(entry: object) -> Route | None:
    """
    Validate one stored route

    Args:
        entry (object): stored item
    Returns:
        Route | None: route, None when it has no event or no endpoint
    """
    identity = _identity(entry)
    if identity is None:
        return None
    item, route_id, name = identity
    events = _strings(item.get("events"))
    endpoints = _strings(item.get("endpoints"))
    if not events or not endpoints:
        return None
    raw_conditions = item.get("conditions")
    conditions = _parse_list(
        raw_conditions if isinstance(raw_conditions, list) else [],
        parse_condition,
        "condition",
    )
    match = _text(item, "match")
    priority = _text(item, "priority")
    return Route(
        id=route_id,
        name=name,
        enabled=item.get("enabled") is not False,
        events=events,
        conditions=tuple(conditions),
        match=match if match in MATCH_MODES else MATCH_MODES[0],
        endpoints=endpoints,
        priority=priority if priority in PRIORITIES else DEFAULT_PRIORITY,
        title=_text(item, "title"),
        message=_text(item, "message"),
    )


def _parse_list(
    raw: object, parse: Callable[[object], Item | None], label: str
) -> list[Item]:
    """
    Parse a stored list, dropping and logging invalid items

    Args:
        raw (object): stored value
        parse (Callable[[object], Item | None]): parser of one item
        label (str): item name for the log
    Returns:
        list[Item]: valid items
    """
    if not isinstance(raw, list):
        return []
    parsed = [parse(entry) for entry in raw]
    if None in parsed:
        logger.warning(
            "Ignored %d invalid notification %s(s).", parsed.count(None), label
        )
    return [item for item in parsed if item is not None]


def parse_endpoints(raw: object) -> list[Endpoint]:
    """
    Read the stored endpoint list

    Args:
        raw (object): value of `notification_endpoints`
    Returns:
        list[Endpoint]: valid endpoints
    """
    return _parse_list(raw, parse_endpoint, "endpoint")


def parse_routes(raw: object) -> list[Route]:
    """
    Read the stored route list

    Args:
        raw (object): value of `notification_routes`
    Returns:
        list[Route]: valid routes
    """
    return _parse_list(raw, parse_route, "route")
