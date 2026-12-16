"""Mail tools: list folders, move mail, forward a mail, send a saved draft."""

import json
from typing import Dict, List

from sqlalchemy import select

from controllers.assistant.people_tools import pick_account
from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam
from controllers.mail import folders, outbox, service, store, uploads
from controllers.mail.drafts import get_draft
from controllers.mail.imap_client import MailServerError
from controllers.mail.smtp_client import MailFile
from controllers.mail.transport import INBOX
from db.models import MailDraft, MailFolder, MailMessage

JsonRow = Dict[str, object]

FORWARD_PREFIXES = ("fwd:", "fw:", "tr:")
FORWARD_SUBJECT_PREFIX = "Fwd: "
FORWARD_SEPARATOR = "---------- Forwarded message ----------"
FORWARD_DATE_FORMAT = "%Y-%m-%d %H:%M"


def mail_folders(args: ToolArgs) -> List[JsonRow]:
    """
    List the server folders of every mail account with their stored mail counts

    Args:
        args (ToolArgs): no arguments
    Returns:
        List[JsonRow]: account address, folder name, unread and total mail
    """
    with store.session_scope() as session:
        emails = {account.id: account.email for account in store.list_accounts(session)}
        return [
            {
                "account": emails.get(str(folder["account_id"]), folder["account_id"]),
                "folder": folder["name"],
                "unread": folder["unread"],
                "total": folder["total"],
            }
            for folder in store.list_folders(session, [])
        ]


def _check_target(target: str) -> None:
    """
    Fail unless the target is the inbox or a folder some account has

    Args:
        target (str): folder name
    Raises:
        ToolError: when no account has this folder
    """
    if target == INBOX:
        return
    with store.session_scope() as session:
        known = session.scalars(select(MailFolder.name).where(MailFolder.name == target)).first()
    if known is None:
        raise ToolError(f"No folder '{target}'. Use mail_folders to list them, or INBOX for the inbox.")


def move_mail(args: ToolArgs) -> JsonRow:
    """
    Move mail into a server folder, or back to the inbox with "INBOX"

    Args:
        args (ToolArgs): ids, folder
    Returns:
        JsonRow: target folder, ids moved and ids left in place
    Raises:
        ToolError: when no id or folder is given, or the folder is unknown
    """
    ids = args.strings("ids")
    target = (args.text("folder") or "").strip()
    if not ids or not target:
        raise ToolError("Give ids (from search_mail) and folder (from mail_folders, or INBOX).")
    _check_target(target)
    moved = folders.move_messages(ids, target)
    return {
        "folder": target,
        "moved": moved,
        "not_moved": [mail_id for mail_id in ids if mail_id not in moved],
    }


def forward_subject(subject: str) -> str:
    """
    Prefix a subject with "Fwd: " unless it already carries a forward prefix

    Args:
        subject (str): original subject
    Returns:
        str: forward subject
    """
    trimmed = subject.strip()
    return trimmed if trimmed.lower().startswith(FORWARD_PREFIXES) else f"{FORWARD_SUBJECT_PREFIX}{trimmed}"


def forward_quote(message: MailMessage) -> str:
    """
    Build the forwarded block: original headers, then the original text

    Args:
        message (MailMessage): forwarded message
    Returns:
        str: block placed below the new text
    """
    sender = f"{message.sender_name} <{message.sender_email}>" if message.sender_name else message.sender_email
    headers = [
        FORWARD_SEPARATOR,
        f"From: {sender}",
        f"Date: {message.date.strftime(FORWARD_DATE_FORMAT)}",
        f"Subject: {message.subject}",
        f"To: {message.recipients}",
        *([f"Cc: {message.cc}"] if message.cc else []),
    ]
    return "\n".join(headers) + f"\n\n{message.body_text}"


def forwarded_message(message_id: str) -> MailMessage:
    """
    Load the stored mail to forward

    Args:
        message_id (str): mail id
    Returns:
        MailMessage: message (detached)
    Raises:
        ToolError: when the mail is unknown or trashed
    """
    with store.session_scope() as session:
        message = session.get(MailMessage, message_id)
        if message is None or message.trashed_at is not None:
            raise ToolError("No mail with this id. Use search_mail to find ids.")
        session.expunge(message)
        return message


def copy_attachments(message: MailMessage) -> List[str]:
    """
    Copy the attachments of a mail into uploads (too large ones skipped)

    Args:
        message (MailMessage): forwarded message
    Returns:
        List[str]: upload ids, in order
    Raises:
        ToolError: when the mail server cannot give the files
    """
    if json.loads(message.attachments or "[]") == []:
        return []
    try:
        files = service.all_attachments(message.id)
    except (MailServerError, store.NotFoundError) as error:
        raise ToolError(f"Could not fetch the attachments: {error}") from error
    stored = uploads.save_forwarded([MailFile(file.filename, file.content_type, file.data) for file in files])
    return [str(item["id"]) for item in stored]


def queue(request: service.SendRequest, draft_id: str | None = None) -> JsonRow:
    """
    Put a message in the Outbox and describe it for the model

    Args:
        request (service.SendRequest): message
        draft_id (Optional[str]): draft removed once queued
    Returns:
        JsonRow: recipients, subject and where to follow the sending
    Raises:
        ToolError: when the account or an attachment is unknown
    """
    try:
        outbox.enqueue(request, draft_id)
    except store.NotFoundError as error:
        raise ToolError(str(error)) from error
    return {"to": request.to, "cc": request.cc, "subject": request.subject, "where": "Mail → Outbox (sending now)"}


def forward_mail(args: ToolArgs) -> JsonRow:
    """
    Forward a stored mail, with its attachments, to new recipients (sent at once)

    Args:
        args (ToolArgs): id, to, cc, body, include_attachments
    Returns:
        JsonRow: recipients, subject and where to follow the sending
    Raises:
        ToolError: when the mail is unknown, no recipient is given or attachments cannot be fetched
    """
    message = forwarded_message(args.required_text("id"))
    recipients = args.strings("to")
    if not recipients:
        raise ToolError("Give at least one recipient in 'to'.")
    attachment_ids = copy_attachments(message) if args.flag("include_attachments", True) else []
    request = service.SendRequest(
        account_id=pick_account(None, message),
        to=recipients,
        cc=args.strings("cc"),
        subject=forward_subject(message.subject),
        body=args.text("body") or "",
        quote=forward_quote(message),
        attachment_ids=attachment_ids,
        forward_of_id=message.id,
    )
    return queue(request)


def draft_request(draft: MailDraft) -> service.SendRequest:
    """
    Build the message a saved draft sends

    Args:
        draft (MailDraft): draft row
    Returns:
        service.SendRequest: message
    Raises:
        ToolError: when the draft has no recipient
    """
    recipients = json.loads(draft.recipients or "[]")
    if not recipients:
        raise ToolError("This draft has no recipient. Add one with update_mail_draft first.")
    return service.SendRequest(
        account_id=draft.account_id,
        to=recipients,
        cc=json.loads(draft.cc or "[]"),
        subject=draft.subject,
        body=draft.body,
        reply_to_id=draft.reply_to_id,
        quote=draft.quote or "",
        body_html=draft.body_html,
        attachment_ids=uploads.decode_ids(draft.attachments),
        bcc=store.decode_list(draft.bcc),
        forward_of_id=draft.forward_of_id,
    )


def send_mail_draft(args: ToolArgs) -> JsonRow:
    """
    Send a draft of the Drafts box (it leaves Drafts once queued)

    Args:
        args (ToolArgs): draft_id
    Returns:
        JsonRow: recipients, subject and where to follow the sending
    Raises:
        ToolError: when the draft is not in Drafts or has no recipient
    """
    draft_id = args.required_text("draft_id")
    try:
        with store.session_scope() as session:
            request = draft_request(get_draft(session, draft_id))
    except store.NotFoundError as error:
        raise ToolError(f"{error} Drafts made with draft_mail give their draft_id.") from error
    return queue(request, draft_id)


MAIL_TOOLS = (
    Tool(
        "mail_folders",
        "List the mail folders of every account (server names, with unread and total mail).",
        mail_folders,
        group="people",
    ),
    Tool(
        "move_mail",
        "Move mail into a folder, or out of a folder back to the inbox with folder INBOX. "
        "Mail already there, trashed, or of an account without that folder stays where it is.",
        move_mail,
        (
            ToolParam("ids", "string[]", "mail ids from search_mail", required=True),
            ToolParam("folder", "string", 'target folder from mail_folders, or "INBOX" for the inbox', required=True),
        ),
        writes=True,
        group="people",
    ),
    Tool(
        "forward_mail",
        "Forward a mail (with its attachments) to new recipients. SENDS it right away from the account "
        "that received it; to let the user review first, use draft_mail instead.",
        forward_mail,
        (
            ToolParam("id", "string", "mail id from search_mail", required=True),
            ToolParam("to", "string[]", "recipient addresses", required=True),
            ToolParam("cc", "string[]", "copy addresses"),
            ToolParam("body", "string", "text written above the forwarded mail, plain"),
            ToolParam("include_attachments", "boolean", "forward the original attachments (default true)"),
        ),
        writes=True,
        group="people",
    ),
    Tool(
        "send_mail_draft",
        "Send a draft from the Drafts box as it is (recipients, subject, body, attachments). "
        "Only when the user asked to send it.",
        send_mail_draft,
        (ToolParam("draft_id", "string", "draft_id returned by draft_mail", required=True),),
        writes=True,
        group="people",
    ),
)
