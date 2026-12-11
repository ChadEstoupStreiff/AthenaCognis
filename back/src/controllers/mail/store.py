"""Database access of the mail client: accounts, messages, senders, priorities."""

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal, get_args

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, defer
from sqlalchemy.sql.elements import ColumnElement, UnaryExpression

from controllers.contact_emails import (
    addresses_of_contact,
    all_addresses,
    contact_id_for,
    find_contact_id,
)
from controllers.mail.imap_client import ServerFolder, ServerLogin
from controllers.mail.parser import MESSAGE_ID, ParsedMail, thread_root_of
from controllers.mail.transport import FOLDER_MAILBOX, AccountLink, FetchCursor
from db import Contact, MailAccount, MailFolder, MailMessage, MailSender, get_db

DEFAULT_FLAG = "normal"
MUTED_FLAG = "muted"
MAX_PAGE = 200
# Byte budget of one INSERT, well under MariaDB's default 16 MiB max_allowed_packet
MAX_INSERT_BYTES = 4 * 1024 * 1024

MailView = Literal[
    "sent",
    "pinned",
    "inbox",
    "priority",
    "others",
    "unread",
    "flagged",
    "blocked",
    "all",
]
MAIL_VIEWS: tuple[str, ...] = get_args(MailView)
# Views whose badge counts every message, not only unread ones.
COUNT_ALL_VIEWS = ("flagged", "blocked", "pinned")
# Large columns the message list never shows: left out of list queries.
LIST_DEFERRED_COLUMNS = (
    MailMessage.body_text,
    MailMessage.body_html,
    MailMessage.headers,
    MailMessage.thread_refs,
)
JsonDict = dict[str, object]
OrderKey = UnaryExpression[bool] | UnaryExpression[datetime]


class NotFoundError(Exception):
    """Requested row does not exist."""


def encode_list(values: list[str]) -> str | None:
    """
    Store a list of strings in a nullable text column

    Args:
        values (list[str]): values (ids, addresses)
    Returns:
        str | None: JSON list, None when empty
    """
    return json.dumps(values) if values else None


def decode_list(raw: str | None) -> list[str]:
    """
    Read a list of strings from a nullable text column

    Args:
        raw (str | None): JSON list or None
    Returns:
        list[str]: values
    """
    return [str(value) for value in json.loads(raw)] if raw else []


@contextmanager
def session_scope() -> Iterator[Session]:
    """
    Open a session, commit on success, roll back on error

    Returns:
        Iterator[Session]: session
    """
    session = get_db()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def utc_now() -> datetime:
    """
    Current naive UTC time (DB convention)

    Returns:
        datetime: now
    """
    return datetime.now(UTC).replace(tzinfo=None)


# MARK: accounts


@dataclass(frozen=True)
class AccountInput:
    """Editable account fields (empty password = keep the stored one)."""

    label: str
    protocol: str
    color: str
    signature: str
    email: str
    username: str
    password: str
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int


def account_view(account: MailAccount) -> JsonDict:
    """
    Serialize an account without its password

    Args:
        account (MailAccount): account
    Returns:
        JsonDict: account
    """
    return {
        "id": account.id,
        "label": account.label,
        "protocol": account.protocol,
        "color": account.color,
        "signature": account.signature or "",
        "email": account.email,
        "username": account.username,
        "imap_host": account.imap_host,
        "imap_port": account.imap_port,
        "smtp_host": account.smtp_host,
        "smtp_port": account.smtp_port,
        "last_sync": account.last_sync.isoformat() if account.last_sync else None,
        "last_error": account.last_error,
    }


def get_account(session: Session, account_id: str) -> MailAccount:
    """
    Load one account

    Args:
        session (Session): session
        account_id (str): account id
    Returns:
        MailAccount: account
    Raises:
        NotFoundError: when the account does not exist
    """
    account = session.get(MailAccount, account_id)
    if account is None:
        raise NotFoundError(f"Mail account {account_id} not found.")
    return account


def list_accounts(session: Session) -> list[MailAccount]:
    """
    List accounts by label

    Args:
        session (Session): session
    Returns:
        list[MailAccount]: accounts
    """
    return list(session.scalars(select(MailAccount).order_by(MailAccount.label)))


def apply_account(account: MailAccount, data: AccountInput) -> None:
    """
    Copy edited fields onto an account (password only when given)

    Args:
        account (MailAccount): account
        data (AccountInput): fields
    """
    account.label = data.label.strip() or data.email
    account.protocol = data.protocol
    account.color = data.color.lower()
    account.signature = data.signature.strip("\n")
    account.email = data.email.strip().lower()
    account.username = data.username.strip() or data.email.strip()
    account.imap_host = data.imap_host.strip()
    account.imap_port = data.imap_port
    # Exchange reads and sends through the same EWS endpoint.
    is_ews = data.protocol == "ews"
    account.smtp_host = account.imap_host if is_ews else data.smtp_host.strip()
    account.smtp_port = account.imap_port if is_ews else data.smtp_port
    if data.password:
        account.password = data.password


def link_of(account: MailAccount) -> AccountLink:
    """
    Server access of an account, usable after the session closes

    Args:
        account (MailAccount): account
    Returns:
        AccountLink: protocol, address and servers
    """
    return AccountLink(
        protocol=account.protocol,
        email=account.email,
        incoming=ServerLogin(
            account.imap_host, account.imap_port, account.username, account.password
        ),
        outgoing=ServerLogin(
            account.smtp_host, account.smtp_port, account.username, account.password
        ),
    )


# MARK: senders


def muted_senders(session: Session, emails: list[str]) -> set[str]:
    """
    Pick the muted addresses among emails

    Args:
        session (Session): session
        emails (list[str]): addresses
    Returns:
        set[str]: muted addresses
    """
    query = select(MailSender.email).where(
        MailSender.email.in_(emails), MailSender.flag == MUTED_FLAG
    )
    return set(session.scalars(query))


def ensure_senders(session: Session, mails: list[ParsedMail]) -> None:
    """
    Create a sender row for every new address (keeps the latest display name)

    Args:
        session (Session): session
        mails (list[ParsedMail]): messages
    """
    names = {mail.sender_email: mail.sender_name for mail in mails}
    known = {
        sender.email: sender
        for sender in session.scalars(
            select(MailSender).where(MailSender.email.in_(names))
        )
    }
    for email, name in names.items():
        if email in known:
            known[email].name = name or known[email].name
        else:
            session.add(MailSender(email=email, name=name, flag=DEFAULT_FLAG, note=""))


def get_sender(session: Session, email: str) -> MailSender:
    """
    Load a sender, creating a default row when unknown

    Args:
        session (Session): session
        email (str): address
    Returns:
        MailSender: sender
    """
    address = email.strip().lower()
    sender = session.get(MailSender, address)
    if sender is None:
        sender = MailSender(email=address, name="", flag=DEFAULT_FLAG, note="")
        session.add(sender)
    return sender


def contact_id_of(session: Session, sender: MailSender) -> str | None:
    """
    Contact of a sender: explicit link, else a contact with the same email

    Args:
        session (Session): session
        sender (MailSender): sender
    Returns:
        str | None: contact id
    """
    if sender.contact_id:
        return sender.contact_id
    return find_contact_id(session, sender.email)


def sender_view(session: Session, sender: MailSender) -> JsonDict:
    """
    Serialize a sender with its contact and message stats

    Args:
        session (Session): session
        sender (MailSender): sender
    Returns:
        JsonDict: sender
    """
    total, unread, last = session.execute(
        select(
            func.count(MailMessage.id),
            func.sum(case((MailMessage.is_read.is_(False), 1), else_=0)),
            func.max(MailMessage.date),
        ).where(MailMessage.sender_email == sender.email, not_trashed())
    ).one()
    return {
        "email": sender.email,
        "name": sender.name,
        "flag": sender.flag,
        "note": sender.note,
        "contact_id": contact_id_of(session, sender),
        "message_count": int(total or 0),
        "unread_count": int(unread or 0),
        "last_date": last.isoformat() if last else None,
    }


def list_senders(
    session: Session, flag: str | None, search: str | None
) -> list[JsonDict]:
    """
    List senders, most recent correspondents first

    Args:
        session (Session): session
        flag (str | None): only this flag
        search (str | None): text in name or email
    Returns:
        list[JsonDict]: senders
    """
    last_date = (
        select(func.max(MailMessage.date))
        .where(MailMessage.sender_email == MailSender.email)
        .scalar_subquery()
    )
    query = (
        select(MailSender).order_by(last_date.desc(), MailSender.email).limit(MAX_PAGE)
    )
    if flag:
        query = query.where(MailSender.flag == flag)
    if search:
        pattern = f"%{search.strip().lower()}%"
        query = query.where(
            or_(
                MailSender.email.like(pattern),
                func.lower(MailSender.name).like(pattern),
            )
        )
    return [sender_view(session, sender) for sender in session.scalars(query)]


def update_sender(
    session: Session, email: str, flag: str | None, note: str | None
) -> MailSender:
    """
    Change how a sender is treated

    Args:
        session (Session): session
        email (str): address
        flag (str | None): new flag, None = unchanged
        note (str | None): new note, None = unchanged
    Returns:
        MailSender: sender
    """
    sender = get_sender(session, email)
    if flag is not None:
        sender.flag = flag
    if note is not None:
        sender.note = note
    return sender


def link_contact(session: Session, email: str) -> str:
    """
    Link a sender to its contact, creating the contact when none matches

    Args:
        session (Session): session
        email (str): address
    Returns:
        str: contact id
    """
    sender = get_sender(session, email)
    contact_id = contact_id_of(session, sender)
    if contact_id is None:
        contact = Contact(
            name=sender.name or sender.email, email=sender.email, notes=sender.note
        )
        session.add(contact)
        session.flush()
        contact_id = str(contact.id)
    sender.contact_id = contact_id
    return contact_id


# MARK: messages


def _in_mailbox(
    account_id: str, mailbox: str, folder: str | None
) -> list[ColumnElement[bool]]:
    """
    Conditions selecting the stored mail of a mailbox (and one server folder)

    Args:
        account_id (str): account id
        mailbox (str): inbox, sent or folder
        folder (str | None): server folder, None = any
    Returns:
        list[ColumnElement[bool]]: conditions
    """
    conditions = [MailMessage.account_id == account_id, MailMessage.mailbox == mailbox]
    if folder is not None:
        conditions.append(MailMessage.folder == folder)
    return conditions


def last_uid(
    session: Session, account_id: str, mailbox: str, folder: str | None = None
) -> int:
    """
    Highest stored UID of a mailbox (or of one of its server folders)

    Args:
        session (Session): session
        account_id (str): account id
        mailbox (str): inbox, sent or folder
        folder (str | None): server folder, None = any
    Returns:
        int: UID, 0 when the mailbox is empty
    """
    query = select(func.max(MailMessage.uid)).where(
        *_in_mailbox(account_id, mailbox, folder)
    )
    return int(session.scalar(query) or 0)


def fetch_cursor(
    session: Session, account_id: str, mailbox: str, folder: str | None = None
) -> FetchCursor:
    """
    Describe what is stored for a mailbox (last UID, last date, known remote ids)

    Args:
        session (Session): session
        account_id (str): account id
        mailbox (str): inbox, sent or folder
        folder (str | None): server folder, None = any
    Returns:
        FetchCursor: cursor
    """
    in_folder = _in_mailbox(account_id, mailbox, folder)
    last_date = session.scalar(select(func.max(MailMessage.date)).where(*in_folder))
    remote_ids = select(MailMessage.remote_id).where(
        *in_folder, MailMessage.remote_id.isnot(None)
    )
    known = {remote_id for remote_id in session.scalars(remote_ids) if remote_id}
    return FetchCursor(last_uid(session, account_id, mailbox, folder), last_date, known)


def replace_folders(
    session: Session, account_id: str, folders: Sequence[ServerFolder]
) -> None:
    """
    Store the server folders of an account (gone ones removed, their mail kept)

    Args:
        session (Session): session
        account_id (str): account id
        folders (Sequence[ServerFolder]): folders with their separator, in server order
    """
    existing = {
        folder.name: folder
        for folder in session.scalars(
            select(MailFolder).where(MailFolder.account_id == account_id)
        )
    }
    listed = {folder.name for folder in folders}
    for name, gone in existing.items():
        if name not in listed:
            session.delete(gone)
    for position, folder in enumerate(folders):
        known = existing.get(folder.name)
        if known is None:
            known = MailFolder(account_id=account_id, name=folder.name)
            session.add(known)
        known.position = position
        known.delimiter = folder.delimiter


def folder_names(session: Session, account_id: str) -> set[str]:
    """
    Names of the stored server folders of an account

    Args:
        session (Session): session
        account_id (str): account id
    Returns:
        set[str]: folder names
    """
    return set(
        session.scalars(
            select(MailFolder.name).where(MailFolder.account_id == account_id)
        )
    )


def list_folders(session: Session, account_ids: Sequence[str]) -> list[JsonDict]:
    """
    List the server folders with their unread and total stored mail

    Args:
        session (Session): session
        account_ids (Sequence[str]): only these accounts, empty for all
    Returns:
        list[JsonDict]: account_id, name, path (hierarchy levels), unread, total
    """
    unread = func.sum(case((MailMessage.is_read.is_(False), 1), else_=0))
    stats = select(
        MailMessage.account_id, MailMessage.folder, func.count(MailMessage.id), unread
    ).where(MailMessage.mailbox == FOLDER_MAILBOX, not_trashed())
    folders = select(MailFolder).order_by(MailFolder.account_id, MailFolder.position)
    if account_ids:
        stats = stats.where(MailMessage.account_id.in_(account_ids))
        folders = folders.where(MailFolder.account_id.in_(account_ids))
    counts = {
        (account_id, name): (int(total), int(unread_count or 0))
        for account_id, name, total, unread_count in session.execute(
            stats.group_by(MailMessage.account_id, MailMessage.folder)
        )
    }
    return [
        {
            "account_id": folder.account_id,
            "name": folder.name,
            "path": ServerFolder(folder.name, folder.delimiter).path(),
            "total": counts.get((folder.account_id, folder.name), (0, 0))[0],
            "unread": counts.get((folder.account_id, folder.name), (0, 0))[1],
        }
        for folder in session.scalars(folders)
    ]


def save_messages(
    session: Session, account_id: str, mails: list[ParsedMail]
) -> list[str]:
    """
    Store new messages, stored folder UIDs skipped (muted senders and sent mail: read)

    Args:
        session (Session): session
        account_id (str): account id
        mails (list[ParsedMail]): parsed messages
    Returns:
        list[str]: ids of the stored messages
    """
    mails = _unstored(session, account_id, mails)
    received = [mail for mail in mails if mail.mailbox == "inbox"]
    if received:
        ensure_senders(session, received)
    muted = muted_senders(session, [mail.sender_email for mail in received])
    rows = [
        _message_row(
            account_id, mail, mail.mailbox == "sent" or mail.sender_email in muted
        )
        for mail in mails
    ]
    for chunk in _insert_chunks(rows, MAX_INSERT_BYTES):
        session.add_all(chunk)
        session.flush()
    return [row.id for row in rows]


def _unstored(
    session: Session, account_id: str, mails: list[ParsedMail]
) -> list[ParsedMail]:
    """
    Drop the messages whose folder UID is already stored (a move raced the sync)

    Args:
        session (Session): session
        account_id (str): account id
        mails (list[ParsedMail]): parsed messages
    Returns:
        list[ParsedMail]: messages not stored yet
    """
    folders = {mail.folder for mail in mails}
    if not folders:
        return mails
    query = select(MailMessage.folder, MailMessage.uid).where(
        MailMessage.account_id == account_id,
        MailMessage.folder.in_(folders),
        MailMessage.uid.in_([mail.uid for mail in mails]),
    )
    stored = {(folder, uid) for folder, uid in session.execute(query)}
    return [mail for mail in mails if (mail.folder, mail.uid) not in stored]


def _row_size(row: MailMessage) -> int:
    """
    Estimate the bytes a message row sends to the database

    Args:
        row (MailMessage): row
    Returns:
        int: size of its large text columns
    """
    texts = (row.body_text, row.body_html, row.attachments, row.recipients, row.cc)
    return sum(len(text.encode()) for text in texts if text)


def _insert_chunks(
    rows: list[MailMessage], max_bytes: int
) -> Iterator[list[MailMessage]]:
    """
    Split rows into groups whose estimated size stays under a byte budget

    Args:
        rows (list[MailMessage]): rows to insert
        max_bytes (int): budget of one group (a larger row goes alone)
    Returns:
        Iterator[list[MailMessage]]: groups, in order
    """
    chunk: list[MailMessage] = []
    chunk_bytes = 0
    for row in rows:
        size = _row_size(row)
        if chunk and chunk_bytes + size > max_bytes:
            yield chunk
            chunk, chunk_bytes = [], 0
        chunk.append(row)
        chunk_bytes += size
    if chunk:
        yield chunk


def _message_row(account_id: str, mail: ParsedMail, force_read: bool) -> MailMessage:
    """
    Build the row of a parsed message

    Args:
        account_id (str): account id
        mail (ParsedMail): message
        force_read (bool): store as read whatever the server says
    Returns:
        MailMessage: row
    """
    return MailMessage(
        account_id=account_id,
        folder=mail.folder,
        uid=mail.uid,
        mailbox=mail.mailbox,
        remote_id=mail.remote_id,
        message_id=mail.message_id,
        thread_refs=mail.thread_refs,
        thread_root=thread_root_of(mail.message_id, mail.thread_refs),
        sender_email=mail.sender_email,
        sender_name=mail.sender_name,
        recipients=mail.recipients,
        cc=mail.cc,
        subject=mail.subject,
        date=mail.date,
        snippet=mail.snippet,
        body_text=mail.body_text,
        body_html=mail.body_html,
        attachments=json.dumps(mail.attachments),
        category=mail.category,
        is_read=mail.is_read or force_read,
        is_flagged=mail.is_flagged,
        headers=json.dumps(mail.headers) if mail.headers else None,
        attachment_bytes=mail.attachment_bytes,
    )


def priority_column() -> ColumnElement[str]:
    """
    SQL priority of a message: blocked → hidden, VIP → high, muted or automated → low,
    known contact → high, anyone else → normal (needs an outer join on MailSender)

    Returns:
        ColumnElement[str]: priority expression
    """
    flag = func.coalesce(MailSender.flag, DEFAULT_FLAG)
    is_contact = or_(
        MailSender.contact_id.isnot(None), MailMessage.sender_email.in_(all_addresses())
    )
    return case(
        (flag == "blocked", "hidden"),
        (flag == "vip", "high"),
        (or_(flag == MUTED_FLAG, MailMessage.category != "person"), "low"),
        (is_contact, "high"),
        else_="normal",
    )


def not_trashed() -> ColumnElement[bool]:
    """
    Condition excluding messages in the Trash (and purged ones)

    Returns:
        ColumnElement[bool]: condition
    """
    return MailMessage.trashed_at.is_(None)


def view_filter(view: str, priority: ColumnElement[str]) -> ColumnElement[bool]:
    """
    Condition selecting the messages of a mailbox view (never trashed ones)

    Args:
        view (str): view name (MAIL_VIEWS)
        priority (ColumnElement[str]): priority expression
    Returns:
        ColumnElement[bool]: condition
    """
    return not_trashed() & _view_condition(view, priority)


def folder_filter(folder: str) -> ColumnElement[bool]:
    """
    Condition selecting the mail fetched from one server folder (never trashed ones)

    Args:
        folder (str): server folder name
    Returns:
        ColumnElement[bool]: condition
    """
    return (
        not_trashed()
        & (MailMessage.mailbox == FOLDER_MAILBOX)
        & (MailMessage.folder == folder)
    )


def _view_condition(view: str, priority: ColumnElement[str]) -> ColumnElement[bool]:
    """
    Condition of a mailbox view, Trash aside

    Args:
        view (str): view name (MAIL_VIEWS)
        priority (ColumnElement[str]): priority expression
    Returns:
        ColumnElement[bool]: condition
    """
    if view == "sent":
        return MailMessage.mailbox == "sent"
    if view == "pinned":
        return MailMessage.is_pinned.is_(True)
    visible = priority != "hidden"
    filters: dict[str, ColumnElement[bool]] = {
        "inbox": priority.in_(("high", "normal")),
        "priority": priority == "high",
        "others": priority == "low",
        "unread": visible & MailMessage.is_read.is_(False),
        "flagged": MailMessage.is_flagged.is_(True),
        "blocked": priority == "hidden",
    }
    received = MailMessage.mailbox == "inbox"
    return received & filters.get(view, visible)


def ids_in_views(
    session: Session, message_ids: list[str], views: list[str]
) -> list[str]:
    """
    Keep the messages that belong to at least one of the views

    Args:
        session (Session): session
        message_ids (list[str]): candidate ids
        views (list[str]): mailbox views
    Returns:
        list[str]: matching ids (empty when no view is given)
    """
    if not message_ids or not views:
        return []
    priority = priority_column()
    statement = (
        select(MailMessage.id)
        .outerjoin(MailSender, MailSender.email == MailMessage.sender_email)
        .where(
            MailMessage.id.in_(message_ids),
            or_(*(view_filter(view, priority) for view in views)),
        )
    )
    return list(session.scalars(statement))


@dataclass(frozen=True)
class MessageFilters:
    """Search filters of the message list (None = not filtered)."""

    from_text: str | None = None
    to_text: str | None = None
    since: date | None = None
    until: date | None = None
    category: str | None = None
    unread: bool | None = None
    attachments: bool | None = None
    subject_text: str | None = None


def _like_pattern(text: str | None) -> str | None:
    """
    Build a LIKE pattern matching a text anywhere

    Args:
        text (str | None): searched text
    Returns:
        str | None: `%text%`, None when blank
    """
    if text is None or not text.strip():
        return None
    return f"%{text.strip()}%"


def text_conditions(filters: MessageFilters) -> list[ColumnElement[bool]]:
    """
    SQL conditions of the sender, recipient and subject text filters

    Args:
        filters (MessageFilters): filters
    Returns:
        list[ColumnElement[bool]]: conditions, all required
    """
    conditions: list[ColumnElement[bool]] = []
    from_pattern = _like_pattern(filters.from_text)
    if from_pattern is not None:
        conditions.append(
            or_(
                MailMessage.sender_email.like(from_pattern),
                MailMessage.sender_name.like(from_pattern),
            )
        )
    to_pattern = _like_pattern(filters.to_text)
    if to_pattern is not None:
        conditions.append(
            or_(MailMessage.recipients.like(to_pattern), MailMessage.cc.like(to_pattern))
        )
    subject_pattern = _like_pattern(filters.subject_text)
    if subject_pattern is not None:
        conditions.append(MailMessage.subject.like(subject_pattern))
    return conditions


def filter_conditions(filters: MessageFilters) -> list[ColumnElement[bool]]:
    """
    SQL conditions of the search filters

    Args:
        filters (MessageFilters): filters
    Returns:
        list[ColumnElement[bool]]: conditions, all required
    """
    conditions = text_conditions(filters)
    if filters.since is not None:
        conditions.append(MailMessage.date >= datetime.combine(filters.since, time.min))
    if filters.until is not None:
        day_after = datetime.combine(filters.until, time.min) + timedelta(days=1)
        conditions.append(MailMessage.date < day_after)
    if filters.category:
        conditions.append(MailMessage.category == filters.category)
    if filters.unread is not None:
        conditions.append(MailMessage.is_read.is_(not filters.unread))
    if filters.attachments is not None:
        has_files = MailMessage.attachments.notin_(("", "[]"))
        conditions.append(has_files if filters.attachments else ~has_files)
    return conditions


@dataclass(frozen=True)
class MessageQuery:
    """Filters of the message list."""

    view: str = "inbox"
    account_ids: tuple[str, ...] = ()
    search: str | None = None
    sender: str | None = None
    limit: int = 50
    offset: int = 0
    contact_id: str | None = None
    filters: MessageFilters = field(default_factory=MessageFilters)
    pinned_first: bool = True
    # Server folder (mailbox "folder"): replaces the view when set.
    folder: str | None = None


def account_filter(account_ids: Sequence[str]) -> ColumnElement[bool]:
    """
    Condition matching mail of the given accounts

    Args:
        account_ids (Sequence[str]): account ids
    Returns:
        ColumnElement[bool]: condition
    """
    return MailMessage.account_id.in_(account_ids)


def contact_filter(contact_id: str) -> ColumnElement[bool]:
    """
    Condition matching mail from a People contact: any of its emails or senders linked to it

    Args:
        contact_id (str): contact id
    Returns:
        ColumnElement[bool]: condition
    """
    contact_email = addresses_of_contact(contact_id)
    linked = select(MailSender.email).where(MailSender.contact_id == contact_id)
    return or_(
        MailMessage.sender_email.in_(contact_email),
        MailMessage.sender_email.in_(linked),
    )


def _search_filter(search: str) -> ColumnElement[bool]:
    """
    Condition matching text in subject, sender or preview

    Args:
        search (str): text
    Returns:
        ColumnElement[bool]: condition
    """
    pattern = f"%{search.strip()}%"
    return or_(
        MailMessage.subject.like(pattern),
        MailMessage.sender_email.like(pattern),
        MailMessage.sender_name.like(pattern),
        MailMessage.snippet.like(pattern),
    )


def list_messages(session: Session, query: MessageQuery) -> list[JsonDict]:
    """
    List messages of a view, newest first

    Args:
        session (Session): session
        query (MessageQuery): filters
    Returns:
        list[JsonDict]: message summaries with sender flag and priority
    """
    priority = priority_column()
    statement = (
        select(
            MailMessage,
            func.coalesce(MailSender.flag, DEFAULT_FLAG),
            priority,
            contact_column(),
        )
        .outerjoin(MailSender, MailSender.email == MailMessage.sender_email)
        .options(*(defer(column) for column in LIST_DEFERRED_COLUMNS))
        .where(
            folder_filter(query.folder)
            if query.folder is not None
            else view_filter(query.view, priority)
        )
        .order_by(*_list_order(query.pinned_first))
        .limit(min(query.limit, MAX_PAGE))
        .offset(query.offset)
    )
    if query.account_ids:
        statement = statement.where(account_filter(query.account_ids))
    if query.sender:
        statement = statement.where(MailMessage.sender_email == query.sender.lower())
    if query.contact_id:
        statement = statement.where(contact_filter(query.contact_id))
    if query.search and query.search.strip():
        statement = statement.where(_search_filter(query.search))
    statement = statement.where(*filter_conditions(query.filters))
    rows = session.execute(statement).all()
    stats = thread_stats(session, [row[0] for row in rows])
    return [
        {
            **message_summary(message, flag, level, contact_id),
            **thread_view(stats.get((message.account_id, message.thread_root))),
        }
        for message, flag, level, contact_id in rows
    ]


@dataclass(frozen=True)
class ThreadStats:
    """Size of a conversation."""

    messages: int
    participants: int


def thread_stats(
    session: Session, messages: Sequence[MailMessage]
) -> dict[tuple[str, str | None], ThreadStats]:
    """
    Count messages and distinct senders of the conversations of listed messages

    Args:
        session (Session): session
        messages (Sequence[MailMessage]): listed messages
    Returns:
        dict[tuple[str, str | None], ThreadStats]: (account id, thread root) → stats
    """
    roots = {message.thread_root for message in messages if message.thread_root}
    if not roots:
        return {}
    statement = (
        select(
            MailMessage.account_id,
            MailMessage.thread_root,
            func.count(
                func.distinct(func.coalesce(MailMessage.message_id, MailMessage.id))
            ),
            func.count(func.distinct(func.lower(MailMessage.sender_email))),
        )
        .where(MailMessage.thread_root.in_(roots), not_trashed())
        .group_by(MailMessage.account_id, MailMessage.thread_root)
    )
    return {
        (account_id, root): ThreadStats(int(count), int(people))
        for account_id, root, count, people in session.execute(statement)
    }


def thread_view(stats: ThreadStats | None) -> JsonDict:
    """
    Serialize the conversation size of a listed message

    Args:
        stats (ThreadStats | None): stats, None = message alone
    Returns:
        JsonDict: thread_count and thread_participants
    """
    if stats is None:
        return {"thread_count": 1, "thread_participants": 1}
    return {
        "thread_count": stats.messages,
        "thread_participants": stats.participants,
    }


def _list_order(pinned_first: bool) -> list[OrderKey]:
    """
    Sort keys of the message list: newest first, optionally pinned mail on top

    Args:
        pinned_first (bool): list pinned mail before the others
    Returns:
        list[OrderKey]: ORDER BY clauses
    """
    newest_first = MailMessage.date.desc()
    if not pinned_first:
        return [newest_first]
    return [MailMessage.is_pinned.desc(), newest_first]


def contact_column() -> ColumnElement[str | None]:
    """
    SQL People contact of a message sender: explicit link, else same email
    (needs an outer join on MailSender)

    Returns:
        ColumnElement[str | None]: contact id or NULL
    """
    same_email = contact_id_for(MailMessage.sender_email).scalar_subquery()
    return func.coalesce(MailSender.contact_id, same_email)


def message_summary(
    message: MailMessage, flag: str, priority: str, contact_id: str | None
) -> JsonDict:
    """
    Serialize the list fields of a message

    Args:
        message (MailMessage): message
        flag (str): sender flag
        priority (str): computed priority
        contact_id (str | None): People contact of the sender
    Returns:
        JsonDict: summary
    """
    return {
        "id": message.id,
        "contact_id": contact_id,
        "account_id": message.account_id,
        "sender_email": message.sender_email,
        "sender_name": message.sender_name,
        "subject": message.subject,
        "date": message.date.isoformat(),
        "snippet": message.snippet,
        "category": message.category,
        "is_read": message.is_read,
        "is_flagged": message.is_flagged,
        "is_pinned": message.is_pinned,
        "activity_flagged_at": (
            message.activity_flagged_at.isoformat()
            if message.activity_flagged_at
            else None
        ),
        "mailbox": message.mailbox,
        "trashed_at": (message.trashed_at.isoformat() if message.trashed_at else None),
        "recipients": message.recipients,
        "has_attachments": message.attachments not in ("", "[]"),
        "summary": message.summary,
        "needs_reply": message.needs_reply,
        "suggested_action": message.suggested_action,
        "preview_title": message.preview_title,
        "preview_text": message.preview_text,
        "sender_flag": flag,
        "priority": priority,
    }


def get_message(session: Session, message_id: str) -> MailMessage:
    """
    Load one message

    Args:
        session (Session): session
        message_id (str): message id
    Returns:
        MailMessage: message
    Raises:
        NotFoundError: when the message does not exist
    """
    message = session.get(MailMessage, message_id)
    if message is None:
        raise NotFoundError(f"Mail {message_id} not found.")
    return message


def message_detail(session: Session, message: MailMessage) -> JsonDict:
    """
    Serialize a message with bodies, attachments and its sender

    Args:
        session (Session): session
        message (MailMessage): message
    Returns:
        JsonDict: message
    """
    sender = sender_view(session, get_sender(session, message.sender_email))
    priority = session.execute(
        select(priority_column())
        .select_from(MailMessage)
        .outerjoin(MailSender, MailSender.email == MailMessage.sender_email)
        .where(MailMessage.id == message.id)
    ).scalar_one()
    return {
        **message_summary(
            message, str(sender["flag"]), priority, _optional_str(sender["contact_id"])
        ),
        "cc": message.cc,
        "body_text": message.body_text,
        "body_html": message.body_html,
        "attachments": json.loads(message.attachments or "[]"),
        "message_id": message.message_id,
        "references": MESSAGE_ID.findall(message.thread_refs or ""),
        "sender": sender,
    }


def _optional_str(value: object) -> str | None:
    """
    Narrow a JSON value to an optional string

    Args:
        value (object): value
    Returns:
        str | None: the string, None otherwise
    """
    return value if isinstance(value, str) else None


def _view_count(view: str, priority: ColumnElement[str]) -> ColumnElement[int]:
    """
    SQL count of the messages of a view (unread only, except COUNT_ALL_VIEWS)

    Args:
        view (str): view name (MAIL_VIEWS)
        priority (ColumnElement[str]): priority expression
    Returns:
        ColumnElement[int]: aggregate counting matching rows
    """
    condition = view_filter(view, priority)
    if view not in COUNT_ALL_VIEWS:
        condition = condition & MailMessage.is_read.is_(False)
    return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)


def view_counts(session: Session, account_ids: Sequence[str]) -> dict[str, int]:
    """
    Count unread messages per view (flagged, blocked, pinned count all) in one query

    Args:
        session (Session): session
        account_ids (Sequence[str]): only these accounts, empty for all
    Returns:
        dict[str, int]: view → count
    """
    priority = priority_column()
    statement = (
        select(*(_view_count(view, priority) for view in MAIL_VIEWS))
        .select_from(MailMessage)
        .outerjoin(MailSender, MailSender.email == MailMessage.sender_email)
        .where(not_trashed())
    )
    if account_ids:
        statement = statement.where(account_filter(account_ids))
    row = session.execute(statement).one()
    return {view: int(count or 0) for view, count in zip(MAIL_VIEWS, row, strict=True)}
