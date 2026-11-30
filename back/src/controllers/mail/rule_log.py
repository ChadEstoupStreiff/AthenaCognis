"""Rule activity: what folder rules did to each mail, and undo."""

import json
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from controllers.mail import store
from controllers.mail.rule_actions import Done, MailSnapshot, undo
from db import MailRuleLog

DEFAULT_LOG_LIMIT = 100
REPLY_MARK = '"type": "reply"'

JsonDict = dict[str, object]


def record(
    account_id: str, rule: tuple[str, str], mail: MailSnapshot, done: Sequence[Done]
) -> None:
    """
    Log the actions a rule did on a mail (nothing when it did nothing)

    Args:
        account_id (str): account id
        rule (tuple[str, str]): rule id and name
        mail (MailSnapshot): mail
        done (Sequence[Done]): actions done
    """
    if not done:
        return
    with store.session_scope() as session:
        session.add(
            MailRuleLog(
                account_id=account_id,
                rule_id=rule[0],
                rule_name=rule[1],
                message_id=mail.message_id,
                sender_email=mail.sender_email,
                subject=mail.subject,
                done=json.dumps([entry.view() for entry in done]),
                created=store.utc_now(),
            )
        )


def recently_replied(
    session: Session, rule_id: str, sender: str, now: datetime, cooldown: timedelta
) -> bool:
    """
    Whether a rule auto-replied to this sender within the cooldown

    Args:
        session (Session): session
        rule_id (str): rule id
        sender (str): sender address
        now (datetime): current naive UTC time
        cooldown (timedelta): period checked (0 = never "recent")
    Returns:
        bool: True when a reply was sent recently
    """
    if cooldown <= timedelta(0):
        return False
    rows = session.scalars(
        select(MailRuleLog.done).where(
            MailRuleLog.rule_id == rule_id,
            MailRuleLog.sender_email == sender,
            MailRuleLog.created >= now - cooldown,
        )
    )
    return any(REPLY_MARK in done for done in rows)


def log_view(entry: MailRuleLog) -> JsonDict:
    """
    Serialize a log entry

    Args:
        entry (MailRuleLog): entry
    Returns:
        JsonDict: fields with the decoded actions
    """
    return {
        "id": entry.id,
        "account_id": entry.account_id,
        "rule_id": entry.rule_id,
        "rule_name": entry.rule_name,
        "message_id": entry.message_id,
        "sender_email": entry.sender_email,
        "subject": entry.subject,
        "done": json.loads(entry.done or "[]"),
        "created": entry.created.isoformat(),
        "undone_at": entry.undone_at.isoformat() if entry.undone_at else None,
    }


def list_log(
    limit: int = DEFAULT_LOG_LIMIT, rule_id: str | None = None
) -> list[JsonDict]:
    """
    List the latest rule activity, newest first

    Args:
        limit (int): maximum entries
        rule_id (str | None): only this rule's activity, None = every rule
    Returns:
        list[JsonDict]: entries
    """
    statement = select(MailRuleLog).order_by(MailRuleLog.created.desc()).limit(limit)
    if rule_id is not None:
        statement = statement.where(MailRuleLog.rule_id == rule_id)
    with store.session_scope() as session:
        return [log_view(entry) for entry in session.scalars(statement)]


def latest_for(session: Session, message_id: str) -> JsonDict | None:
    """
    Latest rule activity of a mail (shown in the reader)

    Args:
        session (Session): session
        message_id (str): mail
    Returns:
        JsonDict | None: entry, None when no rule acted on it
    """
    entry = session.scalars(
        select(MailRuleLog)
        .where(MailRuleLog.message_id == message_id)
        .order_by(MailRuleLog.created.desc())
        .limit(1)
    ).first()
    return None if entry is None else log_view(entry)


def undo_entry(log_id: str) -> list[str]:
    """
    Undo what a rule did to a mail (once)

    Args:
        log_id (str): log entry id
    Returns:
        list[str]: problems met, empty when fully undone
    Raises:
        NotFoundError: unknown or already undone entry
    """
    with store.session_scope() as session:
        entry = session.get(MailRuleLog, log_id)
        if entry is None or entry.undone_at is not None:
            raise store.NotFoundError(f"Rule activity {log_id} not found or undone.")
        message_id, done = entry.message_id, json.loads(entry.done or "[]")
    problems = undo(message_id, done)
    with store.session_scope() as session:
        entry = session.get(MailRuleLog, log_id)
        if entry is not None:
            entry.undone_at = store.utc_now()
    return problems
