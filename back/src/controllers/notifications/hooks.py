"""Turn what happens in the app (mail, rules, Outbox, jobs) into notification events."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from controllers.notifications import events as ev
from controllers.notifications.dispatcher import NotificationDispatcher, emit
from controllers.notifications.links import MESSAGE_ID_FIELD
from controllers.notifications.senders import EMAIL_SUBJECT_PREFIX
from db import get_db
from db.models import MailAccount, MailMessage

# Mail older than this is history pulled by a first sync, not news.
MAX_RECEIVED_AGE = timedelta(days=1)
MAX_RECEIVED_PER_SYNC = 50
PRIORITY_VIEW = "priority"
ACTIVITY_JOB = "ACTIVITY"
JOB_LABELS = {
    "OCR": "OCR",
    "TRANSCRIPTION": "Transcription",
    "SUMMARY": "Summary",
    "TREE": "Document tree",
    "PREVIEW": "Preview",
    "MAIL": "Mail preview",
    "MEETING": "Meeting transcription",
    "MEETING_NOTES": "Meeting notes",
    ACTIVITY_JOB: "Activity generation",
}

logger = logging.getLogger(__name__)

# Accounts whose last background sync failed (already notified).
_failing_accounts: set[str] = set()


def _utc_now() -> datetime:
    """
    Give the current moment as naive UTC (how mail dates are stored)

    Args:
        None
    Returns:
        datetime: naive UTC now
    """
    return datetime.now(UTC).replace(tzinfo=None)


def _received_fields(
    message: MailMessage, account: str, is_high: bool
) -> dict[str, object]:
    """
    Event fields of a received mail

    Args:
        message (MailMessage): message
        account (str): account label
        is_high (bool): True when the mail lands in the Priority box
    Returns:
        dict[str, object]: fields of `mail.received`
    """
    return {
        "account": account,
        "sender": message.sender_email,
        "sender_name": message.sender_name or message.sender_email,
        "subject": message.subject,
        "snippet": message.snippet,
        "category": message.category,
        "priority": "high" if is_high else "normal",
        MESSAGE_ID_FIELD: message.id,
    }


def _high_priority_ids(db: Session, message_ids: list[str]) -> set[str]:
    """
    Messages that land in the Priority box (VIP senders)

    Args:
        db (Session): open session
        message_ids (list[str]): candidates
    Returns:
        set[str]: high priority ids
    """
    # Imported here: the mail package imports this module (cycle).
    from controllers.mail import store

    return set(store.ids_in_views(db, message_ids, [PRIORITY_VIEW]))


def mail_received(message_ids: Sequence[str]) -> None:
    """
    Emit `mail.received` for recent new inbox messages (old ones of a first sync skipped)

    Args:
        message_ids (Sequence[str]): new inbox message ids
    """
    if not message_ids or not NotificationDispatcher.is_active(ev.MAIL_RECEIVED):
        return
    oldest = _utc_now() - MAX_RECEIVED_AGE
    try:
        with get_db() as db:
            rows = db.execute(
                select(MailMessage, MailAccount.label)
                .join(MailAccount, MailAccount.id == MailMessage.account_id)
                .where(MailMessage.id.in_(message_ids), MailMessage.date >= oldest)
                .order_by(MailMessage.date)
                .limit(MAX_RECEIVED_PER_SYNC)
            ).all()
            # Notification mail sent to one's own inbox would notify again (loop).
            fresh = [
                (m, label) for m, label in rows if EMAIL_SUBJECT_PREFIX not in m.subject
            ]
            high = _high_priority_ids(db, [message.id for message, _ in fresh])
            events = [_received_fields(m, label, m.id in high) for m, label in fresh]
    except SQLAlchemyError:
        logger.exception("Could not read new mail for notifications")
        return
    for fields in events:
        emit(ev.MAIL_RECEIVED, fields)


def _account_label(account_id: str) -> str:
    """
    Label of a mail account, its id when unknown

    Args:
        account_id (str): account id
    Returns:
        str: label
    """
    try:
        with get_db() as db:
            label = db.scalar(
                select(MailAccount.label).where(MailAccount.id == account_id)
            )
    except SQLAlchemyError:
        logger.exception("Could not read mail account %s", account_id)
        return account_id
    return label or account_id


def rule_matched(
    rule_name: str,
    account: str,
    sender: str,
    subject: str,
    actions: Sequence[str],
    message_id: str = "",
) -> None:
    """
    Emit `mail.rule_matched`

    Args:
        rule_name (str): rule name
        account (str): account id
        sender (str): sender address
        subject (str): mail subject
        actions (Sequence[str]): actions done
        message_id (str): matched mail (opened from a push notification)
    """
    if not NotificationDispatcher.is_active(ev.MAIL_RULE_MATCHED):
        return
    emit(
        ev.MAIL_RULE_MATCHED,
        {
            "rule": rule_name,
            "account": _account_label(account),
            "sender": sender,
            "subject": subject,
            "actions": ", ".join(actions),
            MESSAGE_ID_FIELD: message_id,
        },
    )


def send_failed(
    account: str, recipients: Sequence[str], subject: str, error: str
) -> None:
    """
    Emit `mail.send_failed`

    Args:
        account (str): sending account id
        recipients (Sequence[str]): recipients
        subject (str): subject
        error (str): server error
    """
    if not NotificationDispatcher.is_active(ev.MAIL_SEND_FAILED):
        return
    emit(
        ev.MAIL_SEND_FAILED,
        {
            "account": _account_label(account),
            "to": ", ".join(recipients),
            "subject": subject,
            "error": error,
        },
    )


def sync_failed(account: str, error: str) -> None:
    """
    Emit `mail.sync_failed` once per outage (repeated failures stay quiet until a success)

    Args:
        account (str): account id
        error (str): server error
    """
    if account in _failing_accounts:
        return
    _failing_accounts.add(account)
    if not NotificationDispatcher.is_active(ev.MAIL_SYNC_FAILED):
        return
    emit(ev.MAIL_SYNC_FAILED, {"account": _account_label(account), "error": error})


def sync_succeeded(account: str) -> None:
    """
    Re-arm `mail.sync_failed` for an account that synced again

    Args:
        account (str): account id
    """
    _failing_accounts.discard(account)


def job_finished(job_name: str, file: str, failed: bool, result: str) -> None:
    """
    Emit `job.completed` or `job.failed`, plus the activity event of an activity job

    Args:
        job_name (str): job manager name (OCR, SUMMARY...)
        file (str): processed file, or period key of an activity job
        failed (bool): True when the job failed
        result (str): result text or error message
    """
    if job_name == ACTIVITY_JOB:
        if failed:
            emit(ev.ACTIVITY_FAILED, {"period": file, "error": result})
        else:
            emit(ev.ACTIVITY_GENERATED, {"period": file, "result": result})
    label = JOB_LABELS.get(job_name, job_name.title())
    if failed:
        emit(ev.JOB_FAILED, {"job": label, "file": file, "error": result})
        return
    emit(ev.JOB_COMPLETED, {"job": label, "file": file, "result": result})
