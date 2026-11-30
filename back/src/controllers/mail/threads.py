"""Conversations: messages linked by Message-ID / References headers."""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from controllers.mail import store
from controllers.mail.parser import MESSAGE_ID
from db import MailMessage

# Deep threads only keep their newest references: enough to find the conversation.
MAX_THREAD_REFS = 20
MAX_THREAD_MESSAGES = 100


def header_ids(message: MailMessage) -> list[str]:
    """
    List the Message-IDs a message refers to, its own last

    Args:
        message (MailMessage): message
    Returns:
        list[str]: unique Message-IDs (with angle brackets), oldest first
    """
    found = MESSAGE_ID.findall(message.thread_refs or "")
    if message.message_id:
        found.append(message.message_id.strip())
    unique = list(dict.fromkeys(found))
    return unique[-MAX_THREAD_REFS:]


def _linked_condition(ids: list[str]) -> ColumnElement[bool]:
    """
    Condition matching a message in the conversation of the given Message-IDs

    Args:
        ids (list[str]): Message-IDs of the conversation
    Returns:
        ColumnElement[bool]: is one of them, or refers to one of them
    """
    refers = [MailMessage.thread_refs.contains(message_id) for message_id in ids]
    return or_(MailMessage.message_id.in_(ids), *refers)


def _dedupe(messages: list[MailMessage], opened: MailMessage) -> list[MailMessage]:
    """
    Keep one copy per Message-ID (inbox + Sent copies), the opened one preferred

    Args:
        messages (list[MailMessage]): conversation, oldest first
        opened (MailMessage): message the conversation was opened from
    Returns:
        list[MailMessage]: messages without duplicates, oldest first
    """
    kept: dict[str, MailMessage] = {}
    for message in messages:
        key = message.message_id or message.id
        if key not in kept or message.id == opened.id:
            kept[key] = message
    return sorted(kept.values(), key=lambda message: message.date)


def thread_messages(session: Session, message: MailMessage) -> list[MailMessage]:
    """
    Collect the conversation of a message, same account, Trash excluded

    Args:
        session (Session): session
        message (MailMessage): opened message
    Returns:
        list[MailMessage]: conversation oldest first (just the message when unlinked)
    """
    ids = header_ids(message)
    if not ids:
        return [message]
    rows = session.scalars(
        select(MailMessage)
        .where(
            MailMessage.account_id == message.account_id,
            store.not_trashed(),
            _linked_condition(ids),
        )
        .order_by(MailMessage.date.desc())
        .limit(MAX_THREAD_MESSAGES)
    ).all()
    return _dedupe([*rows, message], message)
