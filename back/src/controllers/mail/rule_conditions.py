"""Condition trees of folder rules: all/any groups of conditions, each one negatable."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

GROUP_OPS = ("all", "any")
CONDITION_TYPES = ("regex", "ai", "sender", "attachment", "time", "header")
REGEX_FIELDS = ("from", "to", "subject", "body", "any")
# "listed": the sender is one of the condition's `emails`.
SENDER_KINDS = ("contact", "vip", "unknown", "first", "listed")
MAX_LISTED_SENDERS = 100
# Attachment kinds by file extension ("any" = at least one attachment).
ATTACHMENT_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "any": (),
    "pdf": (".pdf",),
    "image": (
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".heic",
        ".bmp",
        ".tif",
        ".tiff",
    ),
    "document": (
        ".doc",
        ".docx",
        ".odt",
        ".rtf",
        ".txt",
        ".xls",
        ".xlsx",
        ".ods",
        ".csv",
        ".ppt",
        ".pptx",
        ".odp",
    ),
    "archive": (".zip", ".rar", ".7z", ".tar", ".gz"),
}
MAX_DEPTH = 4
MAX_ITEMS = 20
MAX_TEXT_CHARS = 500
MAX_AI_DESCRIPTION_CHARS = 10000
MAX_HEADER_NAME_CHARS = 100
DAYS_PER_WEEK = 7
BYTES_PER_KB = 1024
CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

Node = dict[str, object]


class InvalidRuleError(ValueError):
    """The rule cannot be used (bad condition, regex, action or folder)."""


@dataclass
class MailFacts:
    """What the conditions of a rule read about one mail."""

    sender: str
    recipients: str
    subject: str
    body: str
    attachments: list[str]
    attachment_bytes: int | None
    headers: dict[str, str]
    # Received time, naive UTC.
    received: datetime
    # Kinds the sender has: contact, vip, unknown, first.
    sender_kinds: frozenset[str]
    # Bare sender address (sender conditions listing addresses).
    sender_email: str = ""
    # Whether the routing model finds that an AI description fits the mail.
    ai: Callable[[str], bool] = field(default=lambda description: False)


@lru_cache(maxsize=256)
def compile_pattern(pattern: str) -> re.Pattern[str]:
    """
    Compile a rule regex (case-insensitive)

    Args:
        pattern (str): regex
    Returns:
        re.Pattern[str]: compiled regex
    Raises:
        InvalidRuleError: when empty, too long or not a valid regex
    """
    if not pattern.strip():
        raise InvalidRuleError("A regex is empty.")
    if len(pattern) > MAX_TEXT_CHARS:
        raise InvalidRuleError(f"A regex is longer than {MAX_TEXT_CHARS} chars.")
    try:
        return re.compile(pattern, re.IGNORECASE)
    except re.error as error:
        raise InvalidRuleError(f"Invalid regex {pattern!r}: {error}") from error


def _text(node: Node, key: str, max_chars: int = MAX_TEXT_CHARS) -> str:
    """
    Read a required text value of a condition

    Args:
        node (Node): condition
        key (str): value name
        max_chars (int): longest accepted value
    Returns:
        str: text
    Raises:
        InvalidRuleError: when missing, blank or too long
    """
    value = node.get(key)
    if not isinstance(value, str) or not value.strip():
        raise InvalidRuleError(f"A {node.get('type')} condition needs a {key}.")
    if len(value) > max_chars:
        raise InvalidRuleError(f"A {key} is longer than {max_chars} chars.")
    return value


def _choice(node: Node, key: str, allowed: tuple[str, ...]) -> str:
    """
    Read a value that must be one of a few words

    Args:
        node (Node): condition
        key (str): value name
        allowed (tuple[str, ...]): accepted values
    Returns:
        str: value
    Raises:
        InvalidRuleError: when not accepted
    """
    value = node.get(key)
    if value not in allowed:
        raise InvalidRuleError(f"{key} must be one of {', '.join(allowed)}.")
    return str(value)


def _timezone(name: object) -> ZoneInfo:
    """
    Load the time zone of a time condition

    Args:
        name (object): IANA name, e.g. Europe/Paris
    Returns:
        ZoneInfo: zone
    Raises:
        InvalidRuleError: when unknown
    """
    try:
        return ZoneInfo(str(name or "UTC"))
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise InvalidRuleError(f"Unknown time zone {name}.") from error


def _check_emails(emails: object) -> None:
    """
    Validate the addresses of a "sender is one of" condition

    Args:
        emails (object): decoded JSON list
    Raises:
        InvalidRuleError: empty, too long, or holding something that is not an address
    """
    if not isinstance(emails, list) or not 1 <= len(emails) <= MAX_LISTED_SENDERS:
        raise InvalidRuleError(f"List 1 to {MAX_LISTED_SENDERS} sender addresses.")
    for email in emails:
        text = email.strip() if isinstance(email, str) else ""
        if "@" not in text or any(char.isspace() for char in text):
            raise InvalidRuleError(f"Invalid sender address {email!r}.")


def _check_time(node: Node) -> None:
    """
    Validate a time window condition

    Args:
        node (Node): condition
    Raises:
        InvalidRuleError: bad days, clock times or zone
    """
    days = node.get("days", [])
    if not isinstance(days, list) or any(
        not isinstance(day, int) or not 0 <= day < DAYS_PER_WEEK for day in days
    ):
        raise InvalidRuleError("days must be numbers from 0 (Monday) to 6 (Sunday).")
    for key in ("start", "end"):
        if not isinstance(node.get(key), str) or not CLOCK.match(str(node.get(key))):
            raise InvalidRuleError(f"{key} must look like 08:30.")
    _timezone(node.get("tz"))


def _check_condition(node: Node) -> None:
    """
    Validate one condition (not a group)

    Args:
        node (Node): condition
    Raises:
        InvalidRuleError: unknown type or bad values
    """
    kind = _choice(node, "type", CONDITION_TYPES)
    if kind == "regex":
        _choice(node, "field", REGEX_FIELDS)
        compile_pattern(_text(node, "pattern"))
    elif kind == "ai":
        _text(node, "description", MAX_AI_DESCRIPTION_CHARS)
    elif kind == "sender":
        if _choice(node, "value", SENDER_KINDS) == "listed":
            _check_emails(node.get("emails"))
    elif kind == "attachment":
        _choice(node, "kind", tuple(ATTACHMENT_EXTENSIONS))
        min_kb = node.get("min_kb")
        if min_kb is not None and (not isinstance(min_kb, int) or min_kb < 0):
            raise InvalidRuleError("min_kb must be a positive number.")
    elif kind == "time":
        _check_time(node)
    else:
        name = _text(node, "name")
        if len(name) > MAX_HEADER_NAME_CHARS or ":" in name:
            raise InvalidRuleError(f"Invalid header name {name!r}.")
        compile_pattern(_text(node, "pattern"))


def validate(node: object, depth: int = 0) -> None:
    """
    Validate a condition tree: groups {op, items} and conditions {type, ...}

    Args:
        node (object): tree (decoded JSON)
        depth (int): nesting level
    Raises:
        InvalidRuleError: on the first problem found
    """
    if not isinstance(node, dict):
        raise InvalidRuleError("A condition must be an object.")
    if "items" not in node:
        _check_condition(node)
        return
    _choice(node, "op", GROUP_OPS)
    items = node["items"]
    if depth >= MAX_DEPTH:
        raise InvalidRuleError(f"Groups nest at most {MAX_DEPTH} levels.")
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise InvalidRuleError(f"A group holds at most {MAX_ITEMS} conditions.")
    for item in items:
        validate(item, depth + 1)


def ai_descriptions(node: Node) -> list[str]:
    """
    Collect the AI descriptions of a tree, in order

    Args:
        node (Node): valid tree
    Returns:
        list[str]: descriptions
    """
    items = node.get("items")
    if isinstance(items, list):
        return [text for item in items for text in ai_descriptions(item)]
    return [str(node["description"])] if node.get("type") == "ai" else []


def _regex_text(facts: MailFacts, field_name: str) -> str:
    """
    Text a regex condition reads

    Args:
        facts (MailFacts): mail
        field_name (str): from, to, subject, body or any
    Returns:
        str: text
    """
    texts = {
        "from": facts.sender,
        "to": facts.recipients,
        "subject": facts.subject,
        "body": facts.body,
    }
    return "\n".join(texts.values()) if field_name == "any" else texts[field_name]


def _attachment_matches(node: Node, facts: MailFacts) -> bool:
    """
    Whether the mail has attachments of a kind (and a minimum total size)

    Args:
        node (Node): attachment condition
        facts (MailFacts): mail
    Returns:
        bool: True when it matches
    """
    extensions = ATTACHMENT_EXTENSIONS[str(node["kind"])]
    names = [name.lower() for name in facts.attachments]
    found = (
        any(name.endswith(extensions) for name in names) if extensions else bool(names)
    )
    min_kb = node.get("min_kb")
    if not found or not isinstance(min_kb, int):
        return found
    return (facts.attachment_bytes or 0) >= min_kb * BYTES_PER_KB


def _clock(value: object) -> time:
    """
    Parse an HH:MM time

    Args:
        value (object): validated text
    Returns:
        time: time of day
    """
    hours, minutes = str(value).split(":")
    return time(int(hours), int(minutes))


def _time_matches(node: Node, facts: MailFacts) -> bool:
    """
    Whether the mail arrived in the window (local days and hours; may cross midnight)

    Args:
        node (Node): time condition
        facts (MailFacts): mail
    Returns:
        bool: True when inside
    """
    local = facts.received.replace(tzinfo=UTC).astimezone(_timezone(node.get("tz")))
    days = node.get("days") or []
    if isinstance(days, list) and days and local.weekday() not in days:
        return False
    start, end, now = _clock(node["start"]), _clock(node["end"]), local.time()
    if start == end:
        return True
    return start <= now < end if start < end else now >= start or now < end


def _condition_matches(node: Node, facts: MailFacts) -> bool:
    """
    Evaluate one condition, negation aside

    Args:
        node (Node): valid condition
        facts (MailFacts): mail
    Returns:
        bool: True when it matches
    """
    kind = node["type"]
    if kind == "regex":
        text = _regex_text(facts, str(node["field"]))
        return bool(compile_pattern(str(node["pattern"])).search(text))
    if kind == "ai":
        return facts.ai(str(node["description"]))
    if kind == "sender":
        if node["value"] == "listed":
            listed = node.get("emails")
            addresses = listed if isinstance(listed, list) else []
            emails = {str(email).strip().lower() for email in addresses}
            return facts.sender_email.lower() in emails
        return node["value"] in facts.sender_kinds
    if kind == "attachment":
        return _attachment_matches(node, facts)
    if kind == "time":
        return _time_matches(node, facts)
    header = facts.headers.get(str(node["name"]).strip().lower())
    return header is not None and bool(
        compile_pattern(str(node["pattern"])).search(header)
    )


def matches(node: Node, facts: MailFacts) -> bool:
    """
    Evaluate a condition tree (all = every item, any = at least one; `not` negates)

    An empty group sets no filter: it matches every mail, whatever its op.

    Args:
        node (Node): valid tree
        facts (MailFacts): mail
    Returns:
        bool: True when the mail matches
    """
    items = node.get("items")
    if isinstance(items, list):
        results = (matches(item, facts) for item in items)
        if not items:
            found = True
        elif node.get("op") == "all":
            found = all(results)
        else:
            found = any(results)
    else:
        found = _condition_matches(node, facts)
    return not found if node.get("not") else found


def legacy_tree(kind: str, field_name: str, pattern: str) -> Node:
    """
    Condition tree of a rule saved before condition trees existed

    Args:
        kind (str): regex or ai
        field_name (str): matched text of regex rules
        pattern (str): regex or AI description
    Returns:
        Node: one-condition "all" group
    """
    condition: Node = (
        {"type": "ai", "description": pattern}
        if kind == "ai"
        else {"type": "regex", "field": field_name, "pattern": pattern}
    )
    return {"op": "all", "items": [condition]}
