"""Token counts reported by AI providers: read them from their responses."""

from collections.abc import Mapping
from dataclasses import dataclass

# Anthropic input token fields: billed input = plain + cache writes + cache reads
CLAUDE_INPUT_FIELDS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)
CLAUDE_MESSAGE_START = "message_start"


@dataclass
class UsageMeter:
    """Token counts one provider response reported so far (None: not reported)."""

    input_tokens: int | None = None
    output_tokens: int | None = None


def sub_mapping(data: Mapping[str, object], key: str) -> Mapping[str, object]:
    """
    Read a nested object of a decoded JSON response

    Args:
        data (Mapping[str, object]): decoded JSON
        key (str): field name
    Returns:
        Mapping[str, object]: nested object, empty when absent or not an object
    """
    value = data.get(key)
    return value if isinstance(value, Mapping) else {}


def token_field(data: Mapping[str, object], key: str) -> int | None:
    """
    Read a token count field

    Args:
        data (Mapping[str, object]): decoded JSON object
        key (str): field name
    Returns:
        int | None: count, None when absent or not a number
    """
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def sum_fields(data: Mapping[str, object], keys: tuple[str, ...]) -> int | None:
    """
    Add the token count fields present in an object

    Args:
        data (Mapping[str, object]): decoded JSON object
        keys (tuple[str, ...]): field names
    Returns:
        int | None: sum, None when none of the fields is present
    """
    counts = [count for count in (token_field(data, key) for key in keys) if count is not None]
    return sum(counts) if counts else None


def update_meter(meter: UsageMeter, input_tokens: int | None, output_tokens: int | None) -> None:
    """
    Store the counts a response reported (absent counts keep the previous value)

    Args:
        meter (UsageMeter): meter to update
        input_tokens (int | None): input tokens, None when not reported
        output_tokens (int | None): output tokens, None when not reported
    Returns:
        None
    """
    if input_tokens is not None:
        meter.input_tokens = input_tokens
    if output_tokens is not None:
        meter.output_tokens = output_tokens


def read_openai_usage(meter: UsageMeter, data: Mapping[str, object]) -> None:
    """
    Read the usage of an OpenAI-compatible response or chunk (Groq: x_groq.usage)

    Args:
        meter (UsageMeter): meter to update
        data (Mapping[str, object]): decoded response or stream chunk
    Returns:
        None
    """
    usage = sub_mapping(data, "usage") or sub_mapping(sub_mapping(data, "x_groq"), "usage")
    update_meter(
        meter, token_field(usage, "prompt_tokens"), token_field(usage, "completion_tokens")
    )


def read_claude_usage(meter: UsageMeter, data: Mapping[str, object]) -> None:
    """
    Read the usage of an Anthropic response or stream event

    message_start carries the input count (its output count is a placeholder);
    message_delta carries the cumulative output count.

    Args:
        meter (UsageMeter): meter to update
        data (Mapping[str, object]): decoded response or stream event
    Returns:
        None
    """
    if data.get("type") == CLAUDE_MESSAGE_START:
        usage = sub_mapping(sub_mapping(data, "message"), "usage")
        update_meter(meter, sum_fields(usage, CLAUDE_INPUT_FIELDS), None)
        return
    usage = sub_mapping(data, "usage")
    update_meter(meter, sum_fields(usage, CLAUDE_INPUT_FIELDS), token_field(usage, "output_tokens"))


def read_gemini_usage(meter: UsageMeter, data: Mapping[str, object]) -> None:
    """
    Read the usageMetadata of a Gemini response or chunk (thinking counts as output)

    Args:
        meter (UsageMeter): meter to update
        data (Mapping[str, object]): decoded response or stream chunk
    Returns:
        None
    """
    usage = sub_mapping(data, "usageMetadata")
    update_meter(
        meter,
        token_field(usage, "promptTokenCount"),
        sum_fields(usage, ("candidatesTokenCount", "thoughtsTokenCount")),
    )


def read_ollama_usage(meter: UsageMeter, data: Mapping[str, object]) -> None:
    """
    Read the counts of an Ollama response or final chunk

    Args:
        meter (UsageMeter): meter to update
        data (Mapping[str, object]): decoded response or stream chunk
    Returns:
        None
    """
    update_meter(meter, token_field(data, "prompt_eval_count"), token_field(data, "eval_count"))
