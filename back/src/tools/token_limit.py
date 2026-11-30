"""Per-task cap on the size of a request sent to a language model (guards against big bills)."""

import logging
from collections.abc import Mapping, Sequence

from tools.token_count import count_tokens

# Setting `<task>_max_tokens`: empty or non-positive = no limit
SETTING_SUFFIX = "_max_tokens"
# Rough token cost of one image part (no tokenizer can measure it before sending)
IMAGE_TOKEN_ESTIMATE = 300

logger = logging.getLogger(__name__)


class TokenLimitError(ValueError):
    """Request larger than the maximum size set for its task."""


def parse_token_limit(value: object) -> int | None:
    """
    Read a stored token limit

    Args:
        value (object): setting value (number, numeric text, empty or None)
    Returns:
        int | None: limit, None when disabled or invalid
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        limit = int(value)
        return limit if limit > 0 else None
    text = str(value).strip()
    if not text:
        return None
    try:
        return parse_token_limit(float(text))
    except ValueError:
        logger.warning("Invalid token limit %r ignored", value)
        return None


def capped_budget(budget: int, stored_limit: object) -> int:
    """
    Shrink a context budget to the task's token limit

    Args:
        budget (int): tokens the model context allows
        stored_limit (object): `<task>_max_tokens` setting value
    Returns:
        int: smaller of both, the budget alone when no limit is set
    """
    limit = parse_token_limit(stored_limit)
    return budget if limit is None else min(budget, limit)


def messages_tokens(messages: Sequence[Mapping[str, object]]) -> int:
    """
    Count the tokens of a chat message list (images estimated)

    Args:
        messages (Sequence[Mapping[str, object]]): messages with `content` part lists
    Returns:
        int: token count
    """
    total = 0
    for message in messages:
        parts = message.get("content")
        if not isinstance(parts, list):
            continue
        total += sum(part_tokens(part) for part in parts if isinstance(part, Mapping))
    return total


def part_tokens(part: Mapping[str, object]) -> int:
    """
    Count the tokens of one message part

    Args:
        part (Mapping[str, object]): `{"type": "text", "text": ...}` or `{"type": "image", ...}`
    Returns:
        int: token count
    """
    if part.get("type") == "image":
        return IMAGE_TOKEN_ESTIMATE
    text = part.get("text")
    return count_tokens(text) if isinstance(text, str) else 0


def enforce_token_limit(setting_prefix: str, tokens: int, stored_limit: object) -> None:
    """
    Refuse a request larger than the task's token limit

    Args:
        setting_prefix (str): task prefix of the routing settings (for the log)
        tokens (int): size of the request
        stored_limit (object): `<task>_max_tokens` setting value
    Returns:
        None
    Raises:
        TokenLimitError: when the request exceeds the limit
    """
    limit = parse_token_limit(stored_limit)
    if limit is None or tokens <= limit:
        return
    logger.warning(
        "AI >> %s request refused: %d tokens > limit %d", setting_prefix, tokens, limit
    )
    raise TokenLimitError(
        f"Request not sent: about {tokens:,} tokens, above the {limit:,}-token limit of "
        "this task. Raise or clear the limit in AI routing."
    )
