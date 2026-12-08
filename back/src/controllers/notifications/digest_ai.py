"""Smart morning digest: the AI rewrites the plain digest into a short briefing."""

import logging
from collections.abc import Callable

from tools.prompts import PromptsError, render

# AI routing task of the digest (Settings → AI routing), the Assistant's until set.
DIGEST_AI_PREFIX = "notification_digest"
FALLBACK_AI_PREFIX = "chat"
PROMPT_KEY = "notifications.digest"
INSTRUCTION_PROMPT_KEY = "notifications.digest_instruction"
# Longest user instruction kept (same bound as the settings field).
MAX_INSTRUCTION_CHARS = 1_000

LlmCall = Callable[[str], str]
SettingReader = Callable[[str], object]

logger = logging.getLogger(__name__)


class DigestAiError(Exception):
    """The AI could not rewrite the digest."""


def digest_ai_prefix(read: SettingReader) -> str:
    """
    Settings prefix of the digest AI requests

    Args:
        read (SettingReader): setting reader
    Returns:
        str: "notification_digest" when its provider is set, else "chat"
    """
    return DIGEST_AI_PREFIX if read(f"{DIGEST_AI_PREFIX}_type") else FALLBACK_AI_PREFIX


def ask_digest_llm(prompt: str) -> str:
    """
    Send a prompt to the model routed for the morning digest

    Args:
        prompt (str): prompt
    Returns:
        str: answer
    Raises:
        DigestAiError: when the provider fails
    """
    from tools.ai import request_llm
    from tools.provider_errors import ProviderError
    from views.settings import get_setting

    try:
        _, _, answer = request_llm(
            setting_prefix=digest_ai_prefix(get_setting), prompt=prompt
        )
    except (ProviderError, OSError, ValueError, RuntimeError) as error:
        raise DigestAiError(f"AI request failed: {error}") from error
    return str(answer)


def read_instruction(value: object) -> str:
    """
    Read the user's digest instruction setting

    Args:
        value (object): stored value
    Returns:
        str: instruction on one line, at most MAX_INSTRUCTION_CHARS, "" when unset
    """
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:MAX_INSTRUCTION_CHARS]


def smart_summary(
    day_label: str, plain: str, llm: LlmCall, instruction: str = ""
) -> str:
    """
    Rewrite the plain digest into a short prioritized briefing

    Args:
        day_label (str): day of the digest ("Tuesday 08 December")
        plain (str): plain digest text
        llm (LlmCall): prompt → answer
        instruction (str): user's instruction, "" for none
    Returns:
        str: AI briefing
    Raises:
        DigestAiError: when the prompt is missing or the answer is empty
    """
    try:
        note = (
            render(INSTRUCTION_PROMPT_KEY, instruction=instruction)
            if instruction
            else ""
        )
        prompt = render(PROMPT_KEY, date=day_label, digest=plain, instruction=note)
    except PromptsError as error:
        raise DigestAiError(str(error)) from error
    answer = llm(prompt).strip()
    if not answer:
        raise DigestAiError("The AI returned an empty digest.")
    return answer
