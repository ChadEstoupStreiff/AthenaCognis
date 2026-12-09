"""Mail & people tools: read a conversation, save reply drafts, add and update contacts."""

import json

from sqlalchemy import func

from controllers.assistant.registry import Tool, ToolArgs, ToolError, ToolParam, always_taints
from controllers.mail.drafts import DraftContent, get_draft, save_draft
from controllers.mail.uploads import decode_ids
from controllers.mail.store import NotFoundError, decode_list, list_accounts, session_scope
from controllers.mail.threads import thread_messages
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


def draft_mail(args: ToolArgs) -> JsonRow:
    """
    Save a mail in Drafts (never sent): new message or reply

    Args:
        args (ToolArgs): to, cc, subject, body, reply_to_id, account
    Returns:
        JsonRow: draft id and where to find it
    Raises:
        ToolError: when a new message has no recipient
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
    )
    try:
        saved = save_draft(content)
    except NotFoundError as error:
        raise ToolError(str(error)) from error
    return {"draft_id": saved["id"], "to": recipients, "subject": subject, "where": "Mail → Drafts (not sent)"}


def update_mail_draft(args: ToolArgs) -> JsonRow:
    """
    Change the recipients, subject or body of a draft (never sent)

    Args:
        args (ToolArgs): draft_id, to, cc, subject, body
    Returns:
        JsonRow: draft id, recipients and subject after the change
    Raises:
        ToolError: when the draft is not in the Drafts box or nothing changes
    """
    draft_id = args.required_text("draft_id")
    to = args.strings("to") if args.has("to") else None
    cc = args.strings("cc") if args.has("cc") else None
    subject = args.text("subject") if args.has("subject") else None
    body = args.text("body") if args.has("body") else None
    if to is None and cc is None and subject is None and body is None:
        raise ToolError("Give at least one of to, cc, subject or body.")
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
                attachment_ids=decode_ids(draft.attachments),
            )
    except NotFoundError as error:
        raise ToolError(f"{error} Drafts made with draft_mail give their draft_id.") from error
    saved = save_draft(content, draft_id)
    return {"draft_id": saved["id"], "to": saved["to"], "subject": saved["subject"], "where": "Mail → Drafts (not sent)"}


def contact_view(contact: Contact) -> JsonRow:
    """
    Describe a contact

    Args:
        contact (Contact): contact
    Returns:
        JsonRow: id and filled fields
    """
    return {"id": contact.id, **{name: getattr(contact, name) for name in CONTACT_FIELDS if getattr(contact, name)}}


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
        if email and db.query(Contact).filter(func.lower(Contact.email) == email.lower()).first():
            raise ToolError(f"A contact with {email} already exists; use update_contact.")
        fields = {name: args.text(name) for name in CONTACT_FIELDS}
        contact = Contact(**{**fields, "name": args.required_text("name")}, notes="")
        db.add(contact)
        db.commit()
        return contact_view(contact)


def update_contact(args: ToolArgs) -> JsonRow:
    """
    Change fields of a contact, or append to its notes

    Args:
        args (ToolArgs): id, name, email, phone, company, role, description, add_note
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
        note = args.text("add_note")
        if note:
            contact.notes = f"{contact.notes}{NOTES_SEPARATOR}{note}" if contact.notes else note
        db.commit()
        return contact_view(contact)


CONTACT_PARAMS = (
    ToolParam("email", "string", "email address"),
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
        "For a reply, give reply_to_id (recipient and subject are then filled in).",
        draft_mail,
        (
            ToolParam("body", "string", "message text, plain", required=True),
            ToolParam("to", "string[]", "recipient addresses"),
            ToolParam("cc", "string[]", "copy addresses"),
            ToolParam("subject", "string", "subject"),
            ToolParam("reply_to_id", "string", "id of the mail answered, from search_mail"),
            ToolParam("account", "string", "sending account address (default: first account)"),
        ),
        writes=True,
        group="people",
    ),
    Tool(
        "update_mail_draft",
        "Revise a draft saved with draft_mail (never sent): new recipients, subject or body. "
        "Only the arguments given change.",
        update_mail_draft,
        (
            ToolParam("draft_id", "string", "draft_id returned by draft_mail", required=True),
            ToolParam("to", "string[]", "new recipients (replaces them)"),
            ToolParam("cc", "string[]", "new cc (replaces them)"),
            ToolParam("subject", "string", "new subject"),
            ToolParam("body", "string", "new plain text body (replaces it)"),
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
        "Change fields of a contact, or add a line to its notes. Only the given fields change.",
        update_contact,
        (
            ToolParam("id", "string", "contact id from find_contacts", required=True),
            ToolParam("name", "string", "full name"),
            *CONTACT_PARAMS,
            ToolParam("add_note", "string", "text appended to the contact notes"),
        ),
        writes=True,
        group="people",
    ),
)
