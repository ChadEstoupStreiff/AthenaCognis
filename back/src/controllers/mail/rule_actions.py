"""Actions of folder rules: move (or AI folder pick), auto-reply, forward, trash later."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from controllers.mail import folders, outbox, service, store, uploads
from controllers.mail.imap_client import MailServerError
from controllers.mail.rule_conditions import InvalidRuleError
from controllers.mail.smtp_client import MailFile
from db import MailMessage

ACTION_TYPES = ("move", "ai_folder", "reply", "forward", "trash_after")
# Actions deciding where the mail goes: at most one per rule, run last.
DESTINATIONS = ("move", "ai_folder")
MAX_ACTIONS = 6
MAX_SUBJECT_CHARS = 255
MAX_REPLY_CHARS = 10_000
MAX_TRASH_DAYS = 365
# Default: one auto-reply per sender and rule every 4 days (no reply loops);
# a reply action may set its own `cooldown_days` (0 = answer every mail).
DEFAULT_COOLDOWN_DAYS = 4
MAX_COOLDOWN_DAYS = 365
AUTOMATED_PRECEDENCE = ("bulk", "list", "junk")
FORWARD_MARK = "---------- Forwarded message ----------"

Action = dict[str, object]

logger = logging.getLogger(__name__)


class InvalidActionError(InvalidRuleError):
    """The action list of a rule cannot be used."""


@dataclass(frozen=True)
class Done:
    """One action done on a mail, with how to undo it."""

    type: str
    detail: str
    undo: dict[str, object] = field(default_factory=dict)

    def view(self) -> dict[str, object]:
        """
        Serialize for the rule log

        Returns:
            dict[str, object]: type, detail, undo
        """
        return {"type": self.type, "detail": self.detail, "undo": self.undo}


@dataclass(frozen=True)
class MailSnapshot:
    """Mail fields the actions need (read while its row was loaded)."""

    message_id: str
    account_id: str
    sender_email: str
    sender_name: str
    recipients: str
    subject: str
    body_text: str
    date: datetime
    headers: dict[str, str]


def _check_text(action: Action, key: str, limit: int) -> None:
    """
    Require a non-empty text of an action

    Args:
        action (Action): action
        key (str): value name
        limit (int): maximum length
    Raises:
        InvalidActionError: when missing, blank or too long
    """
    value = action.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise InvalidActionError(f"{action['type']} needs a {key} (max {limit} chars).")


def _check_one(action: object, folder_names: set[str]) -> str:
    """
    Validate one action

    Args:
        action (object): decoded JSON action
        folder_names (set[str]): folders of the rule's account
    Returns:
        str: action type
    Raises:
        InvalidActionError: on a bad action
    """
    if not isinstance(action, dict) or action.get("type") not in ACTION_TYPES:
        raise InvalidActionError(
            f"Action type must be one of {', '.join(ACTION_TYPES)}."
        )
    kind = str(action["type"])
    if kind == "move" and action.get("folder") not in folder_names:
        raise InvalidActionError(
            f"Unknown folder {action.get('folder')} for this account."
        )
    if kind == "ai_folder":
        chosen = action.get("folders", [])
        if not isinstance(chosen, list) or not set(chosen) <= folder_names:
            raise InvalidActionError("AI folder pick lists unknown folders.")
    if kind == "reply":
        _check_text(action, "body", MAX_REPLY_CHARS)
        cooldown = action.get("cooldown_days", DEFAULT_COOLDOWN_DAYS)
        if (
            isinstance(cooldown, bool)
            or not isinstance(cooldown, int)
            or not 0 <= cooldown <= MAX_COOLDOWN_DAYS
        ):
            raise InvalidActionError(
                f"Auto-reply cooldown must be 0 to {MAX_COOLDOWN_DAYS} days."
            )
    if kind == "forward":
        to = action.get("to")
        if (
            not isinstance(to, str)
            or "@" not in to
            or any(c.isspace() for c in to.strip())
        ):
            raise InvalidActionError("Forward needs one address like name@example.org.")
    if kind == "trash_after":
        days = action.get("days")
        if (
            isinstance(days, bool)
            or not isinstance(days, int)
            or not 1 <= days <= MAX_TRASH_DAYS
        ):
            raise InvalidActionError(f"Trash after needs 1 to {MAX_TRASH_DAYS} days.")
    return kind


def validate_actions(actions: object, folder_names: set[str]) -> None:
    """
    Validate the action list of a rule (empty: matching mail is left as is, and the
    rules after it are skipped)

    Args:
        actions (object): decoded JSON list
        folder_names (set[str]): folders of the rule's account
    Raises:
        InvalidActionError: not a list, too many, two destinations or a bad action
    """
    if not isinstance(actions, list) or len(actions) > MAX_ACTIONS:
        raise InvalidActionError(f"A rule has at most {MAX_ACTIONS} actions.")
    kinds = [_check_one(action, folder_names) for action in actions]
    if sum(kind in DESTINATIONS for kind in kinds) > 1:
        raise InvalidActionError("A rule moves mail to one folder at most.")


def reply_cooldown(actions: Sequence[Action]) -> timedelta:
    """
    Cooldown of a rule's auto-reply

    Args:
        actions (Sequence[Action]): rule actions
    Returns:
        timedelta: period without a second reply to a sender (0 = every mail answered)
    """
    for action in actions:
        if action.get("type") == "reply":
            days = action.get("cooldown_days", DEFAULT_COOLDOWN_DAYS)
            return timedelta(
                days=days if isinstance(days, int) else DEFAULT_COOLDOWN_DAYS
            )
    return timedelta(days=DEFAULT_COOLDOWN_DAYS)


def is_automated(headers: dict[str, str]) -> bool:
    """
    Whether a mail was sent by a robot or a list (never auto-replied)

    Args:
        headers (dict[str, str]): lowercase headers
    Returns:
        bool: True for automated mail
    """
    auto = headers.get("auto-submitted", "no").strip().lower() != "no"
    bulk = headers.get("precedence", "").strip().lower() in AUTOMATED_PRECEDENCE
    return auto or bulk or "list-id" in headers or "list-unsubscribe" in headers


def _reply(mail: MailSnapshot, action: Action) -> Done:
    """
    Queue an auto-reply to the sender

    Args:
        mail (MailSnapshot): mail
        action (Action): reply action (subject optional, body)
    Returns:
        Done: reply queued
    """
    subject = str(action.get("subject") or "").strip() or f"Re: {mail.subject}"
    request = service.SendRequest(
        mail.account_id, [mail.sender_email], [], subject, str(action["body"])
    )
    queued = outbox.enqueue(request)
    return Done("reply", f"to {mail.sender_email}", {"outgoing_id": queued["id"]})


def forward_quote(mail: MailSnapshot) -> str:
    """
    Quoted original of a forward

    Args:
        mail (MailSnapshot): mail
    Returns:
        str: header block and body
    """
    sender = (
        f"{mail.sender_name} <{mail.sender_email}>"
        if mail.sender_name
        else mail.sender_email
    )
    return (
        f"{FORWARD_MARK}\nFrom: {sender}\nDate: {mail.date.isoformat(timespec='minutes')}"
        f"\nSubject: {mail.subject}\nTo: {mail.recipients}\n\n{mail.body_text}"
    )


def _forward(mail: MailSnapshot, action: Action) -> Done:
    """
    Queue a forward of the mail with its attachments (without them when unreachable)

    Args:
        mail (MailSnapshot): mail
        action (Action): forward action (to)
    Returns:
        Done: forward queued
    """
    try:
        files = service.all_attachments(mail.message_id)
    except MailServerError as error:
        logger.warning("Forward of %s without attachments: %s", mail.message_id, error)
        files = []
    stored = uploads.save_forwarded(
        [MailFile(file.filename, file.content_type, file.data) for file in files]
    )
    to = str(action["to"]).strip()
    request = service.SendRequest(
        mail.account_id,
        [to],
        [],
        f"Fwd: {mail.subject}",
        "",
        quote=forward_quote(mail),
        attachment_ids=[str(item["id"]) for item in stored],
        forward_of_id=mail.message_id,
    )
    queued = outbox.enqueue(request)
    return Done("forward", f"to {to}", {"outgoing_id": queued["id"]})


def _trash_after(mail: MailSnapshot, action: Action) -> Done:
    """
    Schedule the mail for the Trash

    Args:
        mail (MailSnapshot): mail
        action (Action): trash_after action (days)
    Returns:
        Done: schedule set
    """
    days = int(str(action["days"]))
    with store.session_scope() as session:
        message = session.get(MailMessage, mail.message_id)
        if message is not None:
            message.trash_at = store.utc_now() + timedelta(days=days)
    return Done("trash_after", f"in {days} days")


def run_actions(
    mail: MailSnapshot,
    actions: Sequence[Action],
    destination: str | None,
    may_reply: bool,
) -> list[Done]:
    """
    Run a rule's actions on a mail: reply, forward and trash first, then the move

    Args:
        mail (MailSnapshot): mail
        actions (Sequence[Action]): valid actions
        destination (str | None): folder chosen by move/ai_folder, None = stays
        may_reply (bool): False when the sender was auto-replied recently or is a robot
    Returns:
        list[Done]: actions done
    """
    done: list[Done] = []
    for action in actions:
        kind = action["type"]
        if kind == "reply" and may_reply:
            done.append(_reply(mail, action))
        elif kind == "forward":
            done.append(_forward(mail, action))
        elif kind == "trash_after":
            done.append(_trash_after(mail, action))
    if destination is not None and folders.move_messages(
        [mail.message_id], destination
    ):
        done.append(Done("move", destination, {"from": folders.INBOX}))
    return done


def undo(message_id: str, entries: Sequence[dict[str, object]]) -> list[str]:
    """
    Undo logged actions, last first (sent mail cannot come back)

    Args:
        message_id (str): mail
        entries (Sequence[dict[str, object]]): logged Done views
    Returns:
        list[str]: problems met (empty when everything was undone)
    """
    problems: list[str] = []
    for entry in reversed(entries):
        kind, data = entry.get("type"), entry.get("undo")
        info = data if isinstance(data, dict) else {}
        if kind == "move" and not folders.move_messages(
            [message_id], str(info.get("from"))
        ):
            problems.append("The mail could not be moved back.")
        elif kind in ("reply", "forward"):
            problems.extend(_unqueue(str(info.get("outgoing_id"))))
        elif kind == "trash_after":
            _clear_trash_at(message_id)
    return problems


def _unqueue(outgoing_id: str) -> list[str]:
    """
    Remove a queued auto-reply or forward from the Outbox when not sent yet

    Args:
        outgoing_id (str): Outbox id
    Returns:
        list[str]: problem met, empty when removed
    """
    try:
        removed = outbox.discard(outgoing_id)
    except store.NotFoundError:
        return ["A reply or forward was already sent."]
    return [] if removed else ["A reply or forward is being sent."]


def _clear_trash_at(message_id: str) -> None:
    """
    Cancel the scheduled Trash of a mail

    Args:
        message_id (str): mail
    """
    with store.session_scope() as session:
        message = session.get(MailMessage, message_id)
        if message is not None:
            message.trash_at = None
