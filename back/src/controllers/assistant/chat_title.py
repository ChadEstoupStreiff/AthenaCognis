"""AI-chosen conversation title and description: set after the first answer, refreshed when the topic drifts."""

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from controllers.assistant.config import setting_flag
from controllers.assistant.protocol import strip_tool_blocks
from db import get_db
from db.models import ChatSession
from tools.ai import request_llm
from tools.prompts import get_prompt

AUTO_TITLE_SETTING = "chat_auto_title"
TITLE_MAX_LENGTH = 80
DESCRIPTION_MAX_LENGTH = 300
EXCERPT_CHARS = 600
RECENT_MESSAGES = 4
RETITLE_EVERY_USER_MESSAGES = 3
USER_ROLE = "user"
SYSTEM_SENDER_PREFIX = "system-"
CODE_FENCE = "```"

logger = logging.getLogger(__name__)

HistoryMessage = Mapping[str, object]
Generate = Callable[[str], str]


@dataclass(frozen=True)
class TitleUpdate:
    """New title and description of a conversation."""

    title: str
    description: str


def due_for_title(history: Sequence[HistoryMessage]) -> bool:
    """
    Whether to (re)consider the title: after the first answer, then every few user messages

    Args:
        history (Sequence[HistoryMessage]): stored messages, oldest first
    Returns:
        bool: True when a title check should run
    """
    user_messages = sum(1 for message in history if message.get("user") == USER_ROLE)
    return user_messages == 1 or (user_messages > 1 and user_messages % RETITLE_EVERY_USER_MESSAGES == 0)


def excerpt(message: HistoryMessage) -> str:
    """
    One message as a short labelled line

    Args:
        message (HistoryMessage): stored message
    Returns:
        str: "User: ..." or "Assistant: ...", truncated
    """
    is_user = message.get("user") == USER_ROLE
    text = str(message.get("content") or "")
    text = text if is_user else strip_tool_blocks(text)
    return f"{'User' if is_user else 'Assistant'}: {text[:EXCERPT_CHARS].strip()}"


def conversation_excerpt(history: Sequence[HistoryMessage]) -> str:
    """
    First user message plus the latest messages, without errors

    Args:
        history (Sequence[HistoryMessage]): stored messages, oldest first
    Returns:
        str: excerpt lines
    """
    kept = [message for message in history if not str(message.get("user") or "").startswith(SYSTEM_SENDER_PREFIX)]
    if not kept:
        return ""
    picked = [kept[0]] + [message for message in kept[-RECENT_MESSAGES:] if message is not kept[0]]
    return "\n\n".join(excerpt(message) for message in picked)


def parse_title_answer(raw: str, current: TitleUpdate) -> TitleUpdate | None:
    """
    Read the model's {"title", "description"} answer

    Args:
        raw (str): model answer
        current (TitleUpdate): title and description now
    Returns:
        TitleUpdate | None: new values, None when unchanged or unreadable
    """
    text = raw.strip().removeprefix(CODE_FENCE + "json").strip(CODE_FENCE).strip()
    first, last = text.find("{"), text.rfind("}")
    if first == -1 or last <= first:
        return None
    try:
        data = json.loads(text[first : last + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("title"), str) or not data["title"].strip():
        return None
    description = data.get("description")
    update = TitleUpdate(
        data["title"].strip().strip('"')[:TITLE_MAX_LENGTH],
        (description.strip() if isinstance(description, str) else current.description)[:DESCRIPTION_MAX_LENGTH],
    )
    return None if update == current else update


def propose_title(current: TitleUpdate, history: Sequence[HistoryMessage], generate: Generate) -> TitleUpdate | None:
    """
    Ask the model for a title and description fitting the conversation

    Args:
        current (TitleUpdate): title and description now
        history (Sequence[HistoryMessage]): stored messages, oldest first
        generate (Generate): prompt → answer
    Returns:
        TitleUpdate | None: new values, None when the current ones still fit
    """
    conversation = conversation_excerpt(history)
    if not conversation:
        return None
    prompt = (
        get_prompt("chat.title")
        .replace("{title}", current.title)
        .replace("{description}", current.description or "(none)")
        .replace("{conversation}", conversation)
    )
    return parse_title_answer(generate(prompt), current)


def generate_with_chat_model(prompt: str) -> str:
    """
    Run a one-shot prompt on the chat model

    Args:
        prompt (str): full prompt
    Returns:
        str: answer
    """
    _ai_type, _model, answer = request_llm("chat", prompt)
    return str(answer)


def refresh_title(chat_id: str, history: Sequence[HistoryMessage], generate: Generate = generate_with_chat_model) -> bool:
    """
    Update a conversation's title and description when due, enabled and not set by hand

    Args:
        chat_id (str): session id
        history (Sequence[HistoryMessage]): stored messages, oldest first
        generate (Generate): prompt → answer
    Returns:
        bool: True when the title or description changed
    """
    if not setting_flag(AUTO_TITLE_SETTING, True) or not due_for_title(history):
        return False
    with get_db() as db:
        session = db.get(ChatSession, chat_id)
        if session is None or session.auto_title is False:
            return False
        current = TitleUpdate(str(session.title), str(session.description or ""))
    try:
        update = propose_title(current, history, generate)
    except Exception:  # provider errors vary; a title is never worth failing the chat
        logger.exception(f"CHAT >> Title generation failed for session {chat_id}")
        return False
    if update is None:
        return False
    return store_title(chat_id, update)


def store_title(chat_id: str, update: TitleUpdate) -> bool:
    """
    Save a generated title unless the user renamed the conversation meanwhile

    Args:
        chat_id (str): session id
        update (TitleUpdate): new values
    Returns:
        bool: True when saved
    """
    with get_db() as db:
        session = db.get(ChatSession, chat_id)
        if session is None or session.auto_title is False:
            return False
        session.title = update.title
        session.description = update.description or None
        db.commit()
    return True
