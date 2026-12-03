"""Exchange Web Services (on-premises Exchange) through exchangelib."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

from exchangelib import (
    DELEGATE,
    UTC,
    Account,
    Configuration,
    Credentials,
    EWSDateTime,
    FileAttachment,
    HTMLBody,
    Mailbox,
    Message,
)
from exchangelib.errors import EWSError
from exchangelib.folders import Folder

from controllers.mail.imap_client import FetchedMail, MailServerError
from controllers.mail.inline_images import extract_inline_images
from controllers.mail.smtp_client import OutgoingMail, thread_references
from controllers.mail.transport import (
    INBOX,
    AccountLink,
    FetchBatch,
    FetchCursor,
    MailboxKind,
    MailFlag,
    MessageRef,
    MovedMail,
    ServerFolder,
)

HTTP_PREFIXES = ("http://", "https://")
SENT = "Sent"
# Mail folders (folder_class) and the separator of stored folder paths.
MAIL_FOLDER_CLASS = "IPF.Note"
PATH_SEPARATOR = "/"
# Fields every fetched item needs (calendar and other items lack them).
MAIL_ITEM_FIELDS = ("is_read", "mime_content")
# Items received in the same second as the last stored one are refetched, then deduplicated.
OVERLAP = timedelta(seconds=1)

logger = logging.getLogger(__name__)


@contextmanager
def ews_errors(host: str) -> Iterator[None]:
    """
    Turn exchangelib and network errors into MailServerError

    Args:
        host (str): server, for the message
    Returns:
        Iterator[None]: guarded block
    Raises:
        MailServerError: on any EWS or network failure
    """
    try:
        yield
    except (EWSError, OSError, ValueError) as error:
        raise MailServerError(f"Exchange {host}: {error}") from error


def open_account(link: AccountLink) -> Account:
    """
    Connect to a mailbox without autodiscover

    Args:
        link (AccountLink): account; incoming host is a server name or a full EWS URL
    Returns:
        Account: exchangelib account
    """
    server = link.incoming
    credentials = Credentials(server.username, server.password)
    config = (
        Configuration(service_endpoint=server.host, credentials=credentials)
        if server.host.startswith(HTTP_PREFIXES)
        else Configuration(server=server.host, credentials=credentials)
    )
    return Account(
        primary_smtp_address=link.email,
        config=config,
        autodiscover=False,
        access_type=DELEGATE,
    )


def folder_of(account: Account, name: str) -> Folder:
    """
    Folder of a stored message: the inbox, Sent Items, or a path below the mailbox root

    Args:
        account (Account): exchangelib account
        name (str): stored folder name
    Returns:
        Folder: folder
    Raises:
        EWSError: when a folder of the path no longer exists
    """
    if name == SENT:
        return account.sent
    if name == INBOX:
        return account.inbox
    folder = account.msg_folder_root
    for part in name.split(PATH_SEPARATOR):
        folder = folder / part
    return folder


def extra_folder_paths(account: Account) -> list[ServerFolder]:
    """
    Paths of the mail folders below the mailbox root, inbox, Sent Items and Outbox aside

    Args:
        account (Account): exchangelib account
    Returns:
        list[ServerFolder]: paths like "Projects/2026" ("/" separated), in server order
    """
    root = account.msg_folder_root
    prefix = f"{root.absolute}{PATH_SEPARATOR}"
    skipped = {account.inbox.id, account.sent.id, account.outbox.id}
    paths: list[ServerFolder] = []
    for folder in root.walk():
        kind = folder.folder_class or MAIL_FOLDER_CLASS
        if not kind.startswith(MAIL_FOLDER_CLASS) or folder.id in skipped:
            continue
        if folder.absolute.startswith(prefix):
            paths.append(ServerFolder(folder.absolute[len(prefix) :], PATH_SEPARATOR))
    return paths


def to_ews_time(value: datetime) -> EWSDateTime:
    """
    Convert a naive UTC datetime for EWS filters

    Args:
        value (datetime): naive UTC datetime
    Returns:
        EWSDateTime: aware datetime
    """
    return EWSDateTime.from_datetime(value.replace(tzinfo=UTC))


def to_fetched(item: Message, uid: int) -> FetchedMail:
    """
    Convert an EWS item (its MIME content is parsed like IMAP mail)

    Args:
        item (Message): EWS message
        uid (int): local sequence number
    Returns:
        FetchedMail: message
    """
    flag = getattr(item, "flag", None)
    return FetchedMail(
        uid=uid,
        raw=bytes(item.mime_content or b""),
        is_read=bool(item.is_read),
        is_flagged=getattr(flag, "flag_status", None) == "Flagged",
        remote_id=str(item.id),
    )


def is_mail_item(item: object) -> bool:
    """
    Whether an Exchange item is a mail (folders also hold meetings, tasks, contacts)

    Args:
        item (object): exchangelib item
    Returns:
        bool: True for items with a read flag and MIME content
    """
    return all(hasattr(item, name) for name in MAIL_ITEM_FIELDS)


def fetch_named(
    account: Account, name: str, cursor: FetchCursor, limit: int
) -> FetchBatch:
    """
    Fetch the items of a folder received since the last stored one

    Args:
        account (Account): exchangelib account
        name (str): stored folder name
        cursor (FetchCursor): what is already stored
        limit (int): maximum messages
    Returns:
        FetchBatch: folder and new messages, oldest first, numbered after last_uid
    Raises:
        EWSError: when the server fails
    """
    folder = folder_of(account, name)
    query = (
        folder.filter(datetime_received__gte=to_ews_time(cursor.last_date - OVERLAP))
        if cursor.last_date
        else folder.all()
    )
    items = [
        item
        for item in query.order_by("-datetime_received")[:limit]
        if is_mail_item(item)
    ]
    fresh = [item for item in reversed(items) if str(item.id) not in cursor.known_ids]
    mails = [
        to_fetched(item, cursor.last_uid + index)
        for index, item in enumerate(fresh, start=1)
    ]
    return FetchBatch(name, mails)


def ews_body(mail: OutgoingMail) -> tuple[str | HTMLBody, list[FileAttachment]]:
    """
    Build the EWS body: HTML when the message has one, data URI images made inline

    Args:
        mail (OutgoingMail): message
    Returns:
        tuple[str | HTMLBody, list[FileAttachment]]: body and its inline images
    """
    if mail.html_body is None:
        return mail.body, []
    html, images = extract_inline_images(
        mail.html_body, mail.sender_email.split("@")[-1]
    )
    inline = [
        FileAttachment(
            name=f"image{index}.{image.subtype}",
            content=image.data,
            content_type=f"image/{image.subtype}",
            content_id=image.content_id,
            is_inline=True,
        )
        for index, image in enumerate(images, start=1)
    ]
    return HTMLBody(html), inline


def ews_files(mail: OutgoingMail) -> list[FileAttachment]:
    """
    Convert the attached files to EWS file attachments

    Args:
        mail (OutgoingMail): message
    Returns:
        list[FileAttachment]: attachments, in order
    """
    return [
        FileAttachment(
            name=file.filename, content=file.data, content_type=file.content_type
        )
        for file in mail.attachments
    ]


def send_reply(
    account: Account,
    original: Message,
    mail: OutgoingMail,
    body: str | HTMLBody,
    attachments: list[FileAttachment],
) -> None:
    """
    Reply through the original item; with attachments, via a draft (EWS replies take none)

    Args:
        account (Account): exchangelib account
        original (Message): message answered
        mail (OutgoingMail): reply
        body (str | HTMLBody): reply body
        attachments (list[FileAttachment]): files and inline images
    """
    reply = original.create_reply(
        subject=mail.subject,
        body=body,
        to_recipients=mail.to,
        cc_recipients=mail.cc or None,
        bcc_recipients=mail.bcc or None,
    )
    if not attachments:
        reply.send()
        return
    saved = reply.save(account.drafts)
    draft = account.drafts.get(id=saved.id)
    draft.attach(attachments)
    draft.send()


class EwsTransport:
    """Exchange mailbox over EWS (read, mark read, send, reply)."""

    def __init__(self, link: AccountLink) -> None:
        """
        Bind to an account

        Args:
            link (AccountLink): account servers
        """
        self.link = link
        self.host = link.incoming.host

    def check(self) -> None:
        """
        Verify the credentials by reading the inbox size

        Raises:
            MailServerError: when the login fails
        """
        with ews_errors(self.host):
            _ = open_account(self.link).inbox.total_count

    def fetch(
        self, mailbox: MailboxKind, cursor: FetchCursor, limit: int
    ) -> FetchBatch:
        """
        Fetch items of the inbox or Sent Items received since the last stored one

        Args:
            mailbox (MailboxKind): inbox or sent
            cursor (FetchCursor): what is already stored
            limit (int): maximum messages
        Returns:
            FetchBatch: folder and new messages, oldest first, numbered after last_uid
        Raises:
            MailServerError: when the server fails
        """
        name = INBOX if mailbox == "inbox" else SENT
        with ews_errors(self.host):
            return fetch_named(open_account(self.link), name, cursor, limit)

    def list_folders(self) -> list[ServerFolder]:
        """
        List the mail folders besides the inbox and Sent Items

        Returns:
            list[ServerFolder]: folder paths, in server order
        Raises:
            MailServerError: when the server fails
        """
        with ews_errors(self.host):
            return extra_folder_paths(open_account(self.link))

    def create_folder(self, name: str) -> None:
        """
        Create an Exchange mail folder below its parent path (or the mailbox root)

        Args:
            name (str): full folder path
        Raises:
            MailServerError: when the server refuses
        """
        parent_path, _, leaf = name.rpartition(PATH_SEPARATOR)
        with ews_errors(self.host):
            account = open_account(self.link)
            parent = (
                folder_of(account, parent_path)
                if parent_path
                else account.msg_folder_root
            )
            Folder(parent=parent, name=leaf, folder_class=MAIL_FOLDER_CLASS).save()

    def rename_folder(self, old: str, new: str) -> None:
        """
        Rename an Exchange folder (only its last path level changes)

        Args:
            old (str): current path
            new (str): new path (same parent)
        Raises:
            MailServerError: when the server refuses
        """
        with ews_errors(self.host):
            folder = folder_of(open_account(self.link), old)
            folder.name = new.split(PATH_SEPARATOR)[-1]
            folder.save(update_fields=["name"])

    def delete_folder(self, name: str) -> None:
        """
        Delete an Exchange folder and its items

        Args:
            name (str): folder path
        Raises:
            MailServerError: when the server refuses
        """
        with ews_errors(self.host):
            folder_of(open_account(self.link), name).delete()

    def move(self, refs: list[MessageRef], target: str) -> list[MovedMail]:
        """
        Move Exchange items into another folder (the item id changes)

        Args:
            refs (list[MessageRef]): messages
            target (str): target folder path ("INBOX" for the inbox)
        Returns:
            list[MovedMail]: messages moved, with their new item id
        Raises:
            MailServerError: when the server cannot be reached
        """
        with ews_errors(self.host):
            account = open_account(self.link)
            destination = folder_of(account, target)
        moved: list[MovedMail] = []
        for ref in refs:
            if ref.remote_id is None:
                continue
            try:
                with ews_errors(self.host):
                    item = folder_of(account, ref.folder).get(id=ref.remote_id)
                    item.move(destination)
            except MailServerError as error:
                logger.warning("Exchange item not moved: %s", error)
                continue
            new_id = str(item.id) if item.id else None
            moved.append(MovedMail(ref, None, new_id))
        return moved

    def fetch_folders(
        self, cursors: dict[str, FetchCursor], limit: int
    ) -> list[FetchBatch]:
        """
        Fetch new items of several folders with one login (failing folders skipped)

        Args:
            cursors (dict[str, FetchCursor]): folder path → what is already stored
            limit (int): maximum messages per folder
        Returns:
            list[FetchBatch]: messages per folder
        Raises:
            MailServerError: when the server cannot be reached
        """
        with ews_errors(self.host):
            account = open_account(self.link)
        batches: list[FetchBatch] = []
        for name, cursor in cursors.items():
            try:
                with ews_errors(self.host):
                    batches.append(fetch_named(account, name, cursor, limit))
            except MailServerError as error:
                logger.warning("Folder %s not fetched: %s", name, error)
        return batches

    def set_flag(self, ref: MessageRef, flag: MailFlag, enabled: bool) -> str | None:
        """
        Mark read/unread on the server (flags stay local on Exchange)

        Args:
            ref (MessageRef): message
            flag (MailFlag): read or flagged
            enabled (bool): new state
        Returns:
            str | None: error message, None on success
        """
        if flag != "read":
            return "Flags are kept in AthenaCognis only for Exchange accounts."
        if ref.remote_id is None:
            return "Message has no Exchange id."
        try:
            with ews_errors(self.host):
                item = folder_of(open_account(self.link), ref.folder).get(
                    id=ref.remote_id
                )
                item.is_read = enabled
                item.save(update_fields=["is_read"])
        except MailServerError as error:
            logger.warning("EWS read sync failed: %s", error)
            return str(error)
        return None

    def fetch_raw(self, ref: MessageRef) -> bytes:
        """
        Fetch the MIME content of an Exchange item

        Args:
            ref (MessageRef): message
        Returns:
            bytes: RFC 822 message
        Raises:
            MailServerError: when the server fails or the item has no Exchange id
        """
        if ref.remote_id is None:
            raise MailServerError("Message has no Exchange id.")
        with ews_errors(self.host):
            item = folder_of(open_account(self.link), ref.folder).get(id=ref.remote_id)
            return bytes(item.mime_content or b"")

    def send(self, mail: OutgoingMail, reply_to: MessageRef | None) -> None:
        """
        Send, as an Exchange reply when answering a stored message (keeps the thread),
        else with threading headers when set (forwards)

        Args:
            mail (OutgoingMail): message
            reply_to (MessageRef | None): message answered
        Raises:
            MailServerError: when the server refuses
        """
        body, inline = ews_body(mail)
        attachments = inline + ews_files(mail)
        with ews_errors(self.host):
            account = open_account(self.link)
            if reply_to is not None and reply_to.remote_id is not None:
                original = folder_of(account, reply_to.folder).get(
                    id=reply_to.remote_id
                )
                send_reply(account, original, mail, body, attachments)
                return
            Message(
                account=account,
                folder=account.sent,
                subject=mail.subject,
                body=body,
                to_recipients=[Mailbox(email_address=address) for address in mail.to],
                cc_recipients=[Mailbox(email_address=address) for address in mail.cc],
                bcc_recipients=[Mailbox(email_address=address) for address in mail.bcc],
                attachments=attachments,
                in_reply_to=mail.in_reply_to,
                references=thread_references(mail),
            ).send_and_save()
