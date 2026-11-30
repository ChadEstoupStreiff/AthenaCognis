"""Bulk actions on messages selected in the list (read, flag, pin, trash)."""

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, get_args

from sqlalchemy import select
from sqlalchemy.orm import Session

from controllers.mail import store
from controllers.mail.service import ref_of
from controllers.mail.transport import AccountLink, MailFlag, MessageRef, transport_for
from db import MailMessage

BatchAction = Literal["read", "unread", "flag", "unflag", "pin", "unpin", "trash"]
BATCH_ACTIONS: tuple[str, ...] = get_args(BatchAction)
# Server-synced actions: (flag, new state).
SERVER_FLAGS: dict[str, tuple[MailFlag, bool]] = {
    "read": ("read", True),
    "unread": ("read", False),
    "flag": ("flagged", True),
    "unflag": ("flagged", False),
}
PIN_STATES: dict[str, bool] = {"pin": True, "unpin": False}
FLAG_ATTRIBUTES: dict[MailFlag, str] = {"read": "is_read", "flagged": "is_flagged"}

logger = logging.getLogger(__name__)


@dataclass
class FlagPush:
    """Flag changes to push to one account's server."""

    link: AccountLink
    flag: MailFlag
    enabled: bool
    refs: list[MessageRef] = field(default_factory=list)


Pusher = Callable[[list[FlagPush]], None]


def push_flags(pushes: list[FlagPush]) -> None:
    """
    Push flag changes to the servers, logging (not raising) refusals

    Args:
        pushes (list[FlagPush]): changes per account
    """
    for push in pushes:
        transport = transport_for(push.link)
        for ref in push.refs:
            error = transport.set_flag(ref, push.flag, push.enabled)
            if error:
                logger.warning("Bulk %s change kept local only: %s", push.flag, error)


def push_flags_later(pushes: list[FlagPush]) -> None:
    """
    Push flag changes in a background thread (one server login per message is slow)

    Args:
        pushes (list[FlagPush]): changes per account
    """
    if not pushes:
        return
    threading.Thread(
        target=push_flags, args=(pushes,), name="mail-batch-flags", daemon=True
    ).start()


def _flag_messages(
    session: Session, messages: Sequence[MailMessage], flag: MailFlag, enabled: bool
) -> list[FlagPush]:
    """
    Set a server flag locally and collect the changes to push, per account

    Args:
        session (Session): open session holding the messages
        messages (Sequence[MailMessage]): messages (attached to an open session)
        flag (MailFlag): read or flagged
        enabled (bool): new state
    Returns:
        list[FlagPush]: changes per account, unchanged messages left out
    """
    attribute = FLAG_ATTRIBUTES[flag]
    pushes: dict[str, FlagPush] = {}
    for message in messages:
        if getattr(message, attribute) == enabled:
            continue
        setattr(message, attribute, enabled)
        if message.account_id not in pushes:
            account = store.get_account(session, message.account_id)
            pushes[message.account_id] = FlagPush(store.link_of(account), flag, enabled)
        pushes[message.account_id].refs.append(ref_of(message))
    return list(pushes.values())


def apply_batch(
    ids: Sequence[str], action: BatchAction, pusher: Pusher | None = None
) -> int:
    """
    Apply one action to many messages; read/flag changes reach the server afterwards

    Args:
        ids (Sequence[str]): message ids (unknown or trashed ones are skipped)
        action (BatchAction): what to do
        pusher (Pusher | None): sends flag changes to the servers, None = background
    Returns:
        int: messages found and processed
    Raises:
        ValueError: when the action is unknown
    """
    if action not in BATCH_ACTIONS:
        raise ValueError(f"Unknown bulk action {action}.")
    pushes: list[FlagPush] = []
    with store.session_scope() as session:
        messages = session.scalars(
            select(MailMessage).where(MailMessage.id.in_(ids), store.not_trashed())
        ).all()
        if action == "trash":
            trashed_at = store.utc_now()
            for message in messages:
                message.trashed_at = trashed_at
        elif action in PIN_STATES:
            for message in messages:
                message.is_pinned = PIN_STATES[action]
        else:
            pushes = _flag_messages(session, messages, *SERVER_FLAGS[action])
    (pusher or push_flags_later)(pushes)
    return len(messages)
