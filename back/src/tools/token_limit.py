"""Per-task cap on the size of a request sent to a language model (guards against big bills)."""

import logging
import math
from collections.abc import Mapping, Sequence

from PIL import Image, UnidentifiedImageError

from tools.token_count import count_tokens

# Setting `<task>_max_tokens`: empty or non-positive = no limit
SETTING_SUFFIX = "_max_tokens"
# Rough token cost of one image part (no tokenizer can measure it before sending)
IMAGE_TOKEN_ESTIMATE = 300
# Claude: images scaled to this long edge, then about width * height / 750 tokens, at most 1600.
CLAUDE_MAX_EDGE = 1568
CLAUDE_PIXELS_PER_TOKEN = 750
CLAUDE_MAX_IMAGE_TOKENS = 1600
# OpenAI (high detail): fit 2048x2048, short side to 768, then 85 + 170 per 512 px tile.
OPENAI_MAX_EDGE = 2048
OPENAI_SHORT_EDGE = 768
OPENAI_TILE = 512
OPENAI_BASE_TOKENS = 85
OPENAI_TILE_TOKENS = 170
OPENAI_IMAGE_PROVIDERS = ("ChatGPT", "Groq")
# Gemini: 258 tokens for a small image, else per 768 px tile.
GEMINI_TILE = 768
GEMINI_SMALL_EDGE = 384
GEMINI_TILE_TOKENS = 258
# Mistral: fit 1024x1024, one token per 16x16 patch.
MISTRAL_MAX_EDGE = 1024
MISTRAL_PATCH = 16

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


def scaled(width: int, height: int, max_edge: int) -> tuple[float, float]:
    """
    Shrink a size to fit a square box (never enlarged)

    Args:
        width (int): width in pixels
        height (int): height in pixels
        max_edge (int): box side
    Returns:
        tuple[float, float]: new width and height
    """
    ratio = min(1.0, max_edge / max(width, height, 1))
    return width * ratio, height * ratio


def openai_image_tokens(width: int, height: int) -> int:
    """
    Tokens of an image for OpenAI-style providers (high detail)

    Args:
        width (int): width in pixels
        height (int): height in pixels
    Returns:
        int: tokens
    """
    fitted_width, fitted_height = scaled(width, height, OPENAI_MAX_EDGE)
    shrink = min(1.0, OPENAI_SHORT_EDGE / max(1.0, min(fitted_width, fitted_height)))
    tiles = math.ceil(fitted_width * shrink / OPENAI_TILE) * math.ceil(fitted_height * shrink / OPENAI_TILE)
    return OPENAI_BASE_TOKENS + OPENAI_TILE_TOKENS * tiles


def sized_image_tokens(width: int, height: int, ai_type: str) -> int:
    """
    Tokens of an image of a known size, by provider

    Args:
        width (int): width in pixels
        height (int): height in pixels
        ai_type (str): provider value
    Returns:
        int: tokens (the generic estimate for other providers)
    """
    if ai_type == "Claude":
        fitted_width, fitted_height = scaled(width, height, CLAUDE_MAX_EDGE)
        return min(CLAUDE_MAX_IMAGE_TOKENS, math.ceil(fitted_width * fitted_height / CLAUDE_PIXELS_PER_TOKEN))
    if ai_type in OPENAI_IMAGE_PROVIDERS:
        return openai_image_tokens(width, height)
    if ai_type == "Gemini":
        if max(width, height) <= GEMINI_SMALL_EDGE:
            return GEMINI_TILE_TOKENS
        return GEMINI_TILE_TOKENS * math.ceil(width / GEMINI_TILE) * math.ceil(height / GEMINI_TILE)
    if ai_type == "Mistral":
        fitted_width, fitted_height = scaled(width, height, MISTRAL_MAX_EDGE)
        return math.ceil(fitted_width / MISTRAL_PATCH) * math.ceil(fitted_height / MISTRAL_PATCH)
    return IMAGE_TOKEN_ESTIMATE


def image_tokens(path: str, ai_type: str) -> int:
    """
    Tokens an image file costs with a provider

    Args:
        path (str): image file
        ai_type (str): provider value
    Returns:
        int: tokens (the generic estimate when the file cannot be read)
    """
    try:
        with Image.open(path) as image:
            width, height = image.size
    except (OSError, UnidentifiedImageError, ValueError):
        return IMAGE_TOKEN_ESTIMATE
    return sized_image_tokens(width, height, ai_type)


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
    if part.get("type") == "tool_call":
        return count_tokens(f"{part.get('name')} {part.get('arguments')}")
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
