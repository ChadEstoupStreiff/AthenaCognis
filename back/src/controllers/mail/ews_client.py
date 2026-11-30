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
from controllers.mail.smtp_client import OutgoingMail
from controllers.mail.transport import (
    INBOX,
    AccountLink,
    FetchBatch,
    FetchCursor,
    MailboxKind,
    MailFlag,
    MessageRef,
)

HTTP_PREFIXES = ("http://", "https://")
SENT = "Sent"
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
    Folder of a stored message (Sent Items or the inbox)

    Args:
        account (Account): exchangelib account
        name (str): stored folder name
    Returns:
        Folder: folder
    """
    return account.sent if name == SENT else account.inbox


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
            folder = folder_of(open_account(self.link), name)
            query = (
                folder.filter(
                    datetime_received__gte=to_ews_time(cursor.last_date - OVERLAP)
                )
                if cursor.last_date
                else folder.all()
            )
            items = list(query.order_by("-datetime_received")[:limit])
        fresh = [
            item for item in reversed(items) if str(item.id) not in cursor.known_ids
        ]
        mails = [
            to_fetched(item, cursor.last_uid + index)
            for index, item in enumerate(fresh, start=1)
        ]
        return FetchBatch(name, mails)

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
        Send, as an Exchange reply when answering a stored message (keeps the thread)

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
            ).send_and_save()
