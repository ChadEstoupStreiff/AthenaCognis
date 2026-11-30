"""AI folder routing: ask the routing model which rule descriptions fit an email."""

import logging
from collections.abc import Callable, Sequence

from controllers.mail.assistant import AssistantError, json_object
from controllers.mail.llm import MailAiError, ask_routing_llm
from db import MailMessage
from tools.prompts import render

MAX_ROUTING_BODY_CHARS = 2_000

LlmCall = Callable[[str], str]

# Model of Settings → AI routing → Folder routing (Mail assistant until set).
ROUTING_LLM: LlmCall = ask_routing_llm

logger = logging.getLogger(__name__)


def _mail_values(message: MailMessage) -> dict[str, str]:
    """
    Placeholders of the routing prompts describing an email

    Args:
        message (MailMessage): email
    Returns:
        dict[str, str]: sender, recipients, subject, body (truncated)
    """
    return {
        "sender": f"{message.sender_name} <{message.sender_email}>",
        "recipients": message.recipients,
        "subject": message.subject,
        "body": message.body_text.strip()[:MAX_ROUTING_BODY_CHARS],
    }


def build_prompt(message: MailMessage, descriptions: Sequence[str]) -> str:
    """
    Build the routing prompt of one email against numbered rule descriptions

    Args:
        message (MailMessage): email
        descriptions (Sequence[str]): rule descriptions, numbered from 1
    Returns:
        str: prompt
    """
    rules = "\n".join(
        f"{number}. {text.strip()}" for number, text in enumerate(descriptions, start=1)
    )
    return render("mail.routing", **_mail_values(message), rules=rules)


def parse_matches(answer: str, count: int) -> set[int]:
    """
    Read the matching rule numbers of a routing answer

    Args:
        answer (str): raw LLM answer
        count (int): rules offered
    Returns:
        set[int]: 0-based positions of the matching rules (out-of-range numbers dropped)
    Raises:
        AssistantError: when the answer holds no JSON object
    """
    raw = json_object(answer).get("matches")
    if not isinstance(raw, list):
        return set()
    return {
        number - 1
        for number in raw
        if isinstance(number, int)
        and not isinstance(number, bool)
        and 1 <= number <= count
    }


def matching_positions(message: MailMessage, descriptions: Sequence[str]) -> set[int]:
    """
    Ask the routing model which descriptions fit an email (failures count as no match)

    Args:
        message (MailMessage): email
        descriptions (Sequence[str]): AI rule descriptions, in order
    Returns:
        set[int]: 0-based positions of the matching descriptions
    """
    if not descriptions:
        return set()
    try:
        answer = ROUTING_LLM(build_prompt(message, descriptions))
        return parse_matches(answer, len(descriptions))
    except (MailAiError, AssistantError) as error:
        logger.warning("AI routing of %s skipped: %s", message.id, error)
        return set()


def build_folder_prompt(message: MailMessage, labels: Sequence[str]) -> str:
    """
    Build the prompt asking for the best folder of an email

    Args:
        message (MailMessage): email
        labels (Sequence[str]): folder labels, numbered from 1
    Returns:
        str: prompt
    """
    folders = "\n".join(
        f"{number}. {label}" for number, label in enumerate(labels, start=1)
    )
    return render("mail.routing_folder", **_mail_values(message), folders=folders)


def parse_folder(answer: str, count: int) -> int | None:
    """
    Read the chosen folder number of an answer

    Args:
        answer (str): raw LLM answer
        count (int): folders offered
    Returns:
        int | None: 0-based position, None when no valid choice
    Raises:
        AssistantError: when the answer holds no JSON object
    """
    number = json_object(answer).get("folder")
    if isinstance(number, bool) or not isinstance(number, int):
        return None
    return number - 1 if 1 <= number <= count else None


def pick_folder(message: MailMessage, labels: Sequence[str]) -> int | None:
    """
    Ask the routing model for the best folder of an email (failures pick none)

    Args:
        message (MailMessage): email
        labels (Sequence[str]): folder labels
    Returns:
        int | None: 0-based position of the chosen folder, None when none fits
    """
    if not labels:
        return None
    try:
        answer = ROUTING_LLM(build_folder_prompt(message, labels))
        return parse_folder(answer, len(labels))
    except (MailAiError, AssistantError) as error:
        logger.warning("AI folder pick of %s skipped: %s", message.id, error)
        return None
