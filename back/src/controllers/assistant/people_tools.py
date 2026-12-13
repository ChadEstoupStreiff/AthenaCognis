"""Mail & people tools: read a conversation, save reply drafts, add and update contacts."""

import json
from mimetypes import guess_type

from sqlalchemy.orm import Session

from controllers.assistant.read_tools import shared_file
from controllers.assistant.registry import (
    Tool,
    ToolArgs,
    ToolError,
    ToolParam,
    always_taints,
)
from controllers.contact_emails import emails_of, find_contact_id, set_emails
from controllers.mail.drafts import DraftContent, get_draft, save_draft
from controllers.mail.store import (
    NotFoundError,
    decode_list,
    list_accounts,
    session_scope,
)
from controllers.mail.threads import thread_messages
from controllers.mail.uploads import UploadTooLargeError, save_upload, upload_views
from controllers.meetings.speaker_contacts import auto_link
from db import get_db
from db.models import Contact, MailAccount, MailMessage

THREAD_BODY_CHARS = 2500
REPLY_PREFIX = "Re: "
CONTACT_FIELDS = ("name", "email", "phone", "company", "role", "description")
NOTES_SEPARATOR = "\n\n"

JsonRow = dict[str, object]


def mail_thread(args: ToolArgs) -> list[JsonRow]:
    """
    Read the whole conversation of a mail, oldest first

    Args:
        args (ToolArgs): id
    Returns:
        list[JsonRow]: messages with sender, date and body
    Raises:
        ToolError: when the mail is unknown or trashed
    """
    with session_scope() as session:
        message = session.get(MailMessage, args.required_text("id"))
        if message is None or message.trashed_at is not None:
            raise ToolError("No mail with this id. Use search_mail to find ids.")
        return [
            {
                "id": item.id,
                "date": item.date,
                "from": f"{item.sender_name} <{item.sender_email}>",
                "subject": item.subject,
                "body": item.body_text[:THREAD_BODY_CHARS],
            }
            for item in thread_messages(session, message)
        ]


def pick_account(account_email: str | None, replied: MailMessage | None) -> str:
    """
    Choose the account a draft is written from

    Args:
        account_email (Optional[str]): wanted account address
        replied (Optional[MailMessage]): replied message (its account wins)
    Returns:
        str: account id
    Raises:
        ToolError: when there is no account or the address matches none
    """
    if replied is not None:
        return replied.account_id
    with session_scope() as session:
        accounts: list[MailAccount] = list_accounts(session)
        if not accounts:
            raise ToolError("No mail account is set up.")
        if account_email is None:
            return accounts[0].id
        match = next((account for account in accounts if account.email.lower() == account_email.lower()), None)
        if match is None:
            raise ToolError(f"No account '{account_email}'. Accounts: {', '.join(account.email for account in accounts)}.")
        return match.id


def replied_message(reply_to_id: str | None) -> MailMessage | None:
    """
    Load the message a draft answers

    Args:
        reply_to_id (Optional[str]): replied mail id
    Returns:
        Optional[MailMessage]: message (detached), None when not a reply
    Raises:
        ToolError: when the id is unknown
    """
    if reply_to_id is None:
        return None
    with session_scope() as session:
        message = session.get(MailMessage, reply_to_id)
        if message is None:
            raise ToolError("No mail with this reply_to_id. Use search_mail to find ids.")
        session.expunge(message)
        return message


def attach_files(paths: list[str]) -> list[str]:
    """
    Store library or temporary files as mail attachments

    Args:
        paths (list[str]): file paths from search_files or create_temp_file
    Returns:
        list[str]: upload ids, in order
    Raises:
        ToolError: when a file is unknown or too large
    """
    resolved = [shared_file(path) for path in paths]
    ids: list[str] = []
    for path in resolved:
        try:
            upload = save_upload(path.name, guess_type(path.name)[0], path.read_bytes())
        except UploadTooLargeError as error:
            raise ToolError(f"{path.name}: {error}") from error
        ids.append(str(upload["id"]))
    return ids


def kept_attachments(session: Session, raw: str | None, removed_names: list[str]) -> list[str]:
    """
    Attachment ids of a draft without the ones named for removal

    Args:
        session (Session): session
        raw (str | None): stored attachment ids
        removed_names (list[str]): file names to drop
    Returns:
        list[str]: kept upload ids
    Raises:
        ToolError: when a name matches no attachment
    """
    views = upload_views(session, raw)
    names = [str(view["filename"]) for view in views]
    unknown = set(removed_names) - set(names)
    if unknown:
        raise ToolError(f"No attachment named {', '.join(sorted(unknown))}. Attached: {', '.join(names) or 'none'}.")
    return [str(view["id"]) for view in views if view["filename"] not in removed_names]


def draft_mail(args: ToolArgs) -> JsonRow:
    """
    Save a mail in Drafts (never sent): new message or reply

    Args:
        args (ToolArgs): to, cc, subject, body, reply_to_id, account, attachments
    Returns:
        JsonRow: draft id, attachments and where to find it
    Raises:
        ToolError: when a new message has no recipient or an attachment is unknown
    """
    replied = replied_message(args.text("reply_to_id"))
    recipients = args.strings("to") or ([replied.sender_email] if replied else [])
    if not recipients:
        raise ToolError("Give at least one recipient in 'to'.")
    subject = args.text("subject") or (
        replied.subject if replied and replied.subject.startswith(REPLY_PREFIX) else f"{REPLY_PREFIX}{replied.subject}" if replied else ""
    )
    content = DraftContent(
        account_id=pick_account(args.text("account"), replied),
        kind="reply" if replied else "new",
        to=recipients,
        cc=args.strings("cc"),
        subject=subject,
        body=args.required_text("body"),
        reply_to_id=replied.id if replied else None,
        attachment_ids=attach_files(args.strings("attachments")),
    )
    try:
        saved = save_draft(content)
    except NotFoundError as error:
        raise ToolError(str(error)) from error
    return draft_result(saved)


def draft_result(saved: JsonRow) -> JsonRow:
    """
    Describe a saved draft for the model

    Args:
        saved (JsonRow): draft as returned by save_draft
    Returns:
        JsonRow: draft id, recipients, subject, attachment names and where to find it
    """
    attachments = saved.get("attachments")
    items = attachments if isinstance(attachments, list) else []
    names = [str(item["filename"]) for item in items if isinstance(item, dict)]
    return {
        "draft_id": saved["id"],
        "to": saved["to"],
        "subject": saved["subject"],
        "attachments": names,
        "where": "Mail → Drafts (not sent)",
    }


def update_mail_draft(args: ToolArgs) -> JsonRow:
    """
    Change the recipients, subject, body or attachments of a draft (never sent)

    Args:
        args (ToolArgs): draft_id, to, cc, subject, body, add_attachments, remove_attachments
    Returns:
        JsonRow: draft id, recipients, subject and attachments after the change
    Raises:
        ToolError: when the draft is not in the Drafts box, an attachment is unknown or nothing changes
    """
    draft_id = args.required_text("draft_id")
    to = args.strings("to") if args.has("to") else None
    cc = args.strings("cc") if args.has("cc") else None
    subject = args.text("subject") if args.has("subject") else None
    body = args.text("body") if args.has("body") else None
    added, removed = args.strings("add_attachments"), args.strings("remove_attachments")
    if to is None and cc is None and subject is None and body is None and not added and not removed:
        raise ToolError("Give at least one of to, cc, subject, body, add_attachments or remove_attachments.")
    new_ids = attach_files(added)
    try:
        with session_scope() as session:
            draft = get_draft(session, draft_id)
            content = DraftContent(
                account_id=draft.account_id,
                kind=draft.kind,
                to=to if to is not None else json.loads(draft.recipients),
                cc=cc if cc is not None else json.loads(draft.cc),
                bcc=decode_list(draft.bcc),
                subject=subject if subject is not None else draft.subject,
                body=body if body is not None else draft.body,
                quote=draft.quote or "",
                reply_to_id=draft.reply_to_id,
                forward_of_id=draft.forward_of_id,
                # A new plain body replaces the formatted one.
                body_html=None if body is not None else draft.body_html,
                attachment_ids=kept_attachments(session, draft.attachments, removed) + new_ids,
            )
    except NotFoundError as error:
        raise ToolError(f"{error} Drafts made with draft_mail give their draft_id.") from error
    return draft_result(save_draft(content, draft_id))


def contact_view(db: Session, contact: Contact) -> JsonRow:
    """
    Describe a contact

    Args:
        db (Session): session
        contact (Contact): contact
    Returns:
        JsonRow: id, filled fields and other email addresses
    """
    view: JsonRow = {"id": contact.id, **{name: getattr(contact, name) for name in CONTACT_FIELDS if getattr(contact, name)}}
    other_emails = emails_of(db, contact)[1:]
    if other_emails:
        view["other_emails"] = other_emails
    return view


def add_contact(args: ToolArgs) -> JsonRow:
    """
    Add a person to the contacts (refused when the email is already known)

    Args:
        args (ToolArgs): name, email, phone, company, role, description
    Returns:
        JsonRow: new contact
    Raises:
        ToolError: when a contact already has this email
    """
    email = args.text("email")
    with get_db() as db:
        if email and find_contact_id(db, email):
            raise ToolError(f"A contact with {email} already exists; use update_contact.")
        fields = {name: args.text(name) for name in CONTACT_FIELDS}
        contact = Contact(**{**fields, "name": args.required_text("name")}, notes="")
        db.add(contact)
        db.commit()
        auto_link(str(contact.id))
        return contact_view(db, contact)


def update_contact(args: ToolArgs) -> JsonRow:
    """
    Change fields of a contact, or append to its notes

    Args:
        args (ToolArgs): id, name, email, phone, company, role, description, add_email, add_note
    Returns:
        JsonRow: updated contact
    Raises:
        ToolError: when the contact is unknown
    """
    with get_db() as db:
        contact = db.get(Contact, args.required_text("id"))
        if contact is None:
            raise ToolError("No contact with this id. Use find_contacts to find ids.")
        for name in CONTACT_FIELDS:
            value = args.text(name)
            if value is not None:
                setattr(contact, name, value)
        set_emails(db, contact, [*emails_of(db, contact), args.text("add_email")])
        note = args.text("add_note")
        if note:
            contact.notes = f"{contact.notes}{NOTES_SEPARATOR}{note}" if contact.notes else note
        db.commit()
        auto_link(str(contact.id))
        return contact_view(db, contact)


CONTACT_PARAMS = (
    ToolParam("email", "string", "main email address"),
    ToolParam("phone", "string", "phone number"),
    ToolParam("company", "string", "company or institution"),
    ToolParam("role", "string", "job title or role"),
    ToolParam("description", "string", "who they are, how you know them"),
)

PEOPLE_TOOLS = (
    Tool(
        "mail_thread",
        "Read the whole conversation a mail belongs to, oldest first.",
        mail_thread,
        (ToolParam("id", "string", "mail id from search_mail", required=True),),
        group="people",
        taints=always_taints,
    ),
    Tool(
        "draft_mail",
        "Write a mail and save it in Drafts for the user to review and send. Never sends anything. "
        "For a reply, give reply_to_id (recipient and subject are then filled in). "
        "Attach documents with attachments (library files or files made with create_temp_file).",
        draft_mail,
        (
            ToolParam("body", "string", "message text, plain", required=True),
            ToolParam("to", "string[]", "recipient addresses"),
            ToolParam("cc", "string[]", "copy addresses"),
            ToolParam("subject", "string", "subject"),
            ToolParam("reply_to_id", "string", "id of the mail answered, from search_mail"),
            ToolParam("account", "string", "sending account address (default: first account)"),
            ToolParam("attachments", "string[]", "files to attach: library paths from search_files or paths from create_temp_file"),
        ),
        writes=True,
        group="people",
    ),
    Tool(
        "update_mail_draft",
        "Revise a draft saved with draft_mail (never sent): new recipients, subject, body or attachments. "
        "Only the arguments given change.",
        update_mail_draft,
        (
            ToolParam("draft_id", "string", "draft_id returned by draft_mail", required=True),
            ToolParam("to", "string[]", "new recipients (replaces them)"),
            ToolParam("cc", "string[]", "new cc (replaces them)"),
            ToolParam("subject", "string", "new subject"),
            ToolParam("body", "string", "new plain text body (replaces it)"),
            ToolParam("add_attachments", "string[]", "files to attach: library paths or paths from create_temp_file"),
            ToolParam("remove_attachments", "string[]", "file names of attachments to remove"),
        ),
        writes=True,
        group="people",
    ),
    Tool(
        "add_contact",
        "Add a person to the contacts (e.g. from a mail signature).",
        add_contact,
        (ToolParam("name", "string", "full name", required=True), *CONTACT_PARAMS),
        writes=True,
        group="people",
    ),
    Tool(
        "update_contact",
        "Change fields of a contact, add an extra email address, or add a line to its notes. "
        "Only the given fields change.",
        update_contact,
        (
            ToolParam("id", "string", "contact id from find_contacts", required=True),
            ToolParam("name", "string", "full name"),
            *CONTACT_PARAMS,
            ToolParam("add_email", "string", "extra email address kept beside the main one"),
            ToolParam("add_note", "string", "text appended to the contact notes"),
        ),
        writes=True,
        group="people",
    ),
)
